"""Live PubMed search client using NCBI E-utilities (esearch + efetch) with timeouts & retries."""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import httpx
from langsmith import traceable

from src.config import (
    AuthenticationError,
    InvalidInputError,
    Settings,
    TransientAPIError,
    get_settings,
    redact_secrets,
)
from src.schemas import StudyRecord

logger = logging.getLogger(__name__)

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


class PubMedClient:
    """Resilient client for live public clinical literature search on PubMed."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._http = http_client

    def _get_with_retries(self, url: str, params: dict[str, Any]) -> httpx.Response:
        """Execute HTTP GET with timeout, bounded retries, and error classification."""
        attempts = 0
        last_error: Exception | None = None

        # Attach polite NCBI headers/params without exposing keys in logs
        request_params = dict(params)
        if self.settings.ncbi_email:
            request_params["email"] = self.settings.ncbi_email
        if self.settings.ncbi_api_key:
            request_params["api_key"] = self.settings.ncbi_api_key

        while attempts < self.settings.max_api_retries:
            attempts += 1
            try:
                if self._http is not None:
                    resp = self._http.get(
                        url,
                        params=request_params,
                        timeout=self.settings.request_timeout_seconds,
                    )
                else:
                    with httpx.Client(timeout=self.settings.request_timeout_seconds) as client:
                        resp = client.get(url, params=request_params)

                if resp.status_code == 200:
                    return resp
                if resp.status_code in (401, 403):
                    raise AuthenticationError(
                        f"PubMed API rejected credentials (HTTP {resp.status_code})."
                    )
                if resp.status_code == 400:
                    raise InvalidInputError(
                        f"PubMed API rejected malformed query (HTTP 400): {redact_secrets(resp.text[:200])}"
                    )
                if resp.status_code in (408, 429, 500, 502, 503, 504):
                    last_error = TransientAPIError(
                        f"Transient PubMed HTTP {resp.status_code} on attempt {attempts}"
                    )
                else:
                    last_error = TransientAPIError(
                        f"Unexpected PubMed HTTP {resp.status_code}"
                    )

            except (AuthenticationError, InvalidInputError):
                raise
            except (httpx.TimeoutException, httpx.NetworkError, httpx.ConnectError) as exc:
                last_error = TransientAPIError(
                    f"PubMed network/timeout error on attempt {attempts}: {redact_secrets(str(exc))}"
                )

            if attempts < self.settings.max_api_retries:
                backoff = self.settings.retry_backoff_base_seconds * (2 ** (attempts - 1))
                logger.warning(
                    "PubMed request failed (attempt %d/%d). Retrying in %.1fs: %s",
                    attempts,
                    self.settings.max_api_retries,
                    backoff,
                    redact_secrets(str(last_error)),
                )
                time.sleep(backoff)

        raise TransientAPIError(
            f"PubMed API failed after {self.settings.max_api_retries} attempts: "
            f"{redact_secrets(str(last_error))}"
        )

    @staticmethod
    def _extract_year(article_elem: ET.Element) -> int | None:
        """Extract 4-digit publication year from PubMed XML."""
        for path in (
            ".//Journal/JournalIssue/PubDate/Year",
            ".//Journal/JournalIssue/PubDate/MedlineDate",
            ".//ArticleDate/Year",
        ):
            elem = article_elem.find(path)
            if elem is not None and elem.text:
                digits = "".join(ch for ch in elem.text[:4] if ch.isdigit())
                if len(digits) == 4:
                    return int(digits)
        return None

    @staticmethod
    def _extract_abstract(article_elem: ET.Element) -> str:
        """Extract full abstract text, preserving labeled sections (e.g., METHODS, RESULTS)."""
        parts: list[str] = []
        for elem in article_elem.findall(".//Abstract/AbstractText"):
            text = "".join(elem.itertext()).strip()
            if not text:
                continue
            label = elem.attrib.get("Label")
            parts.append(f"{label}: {text}" if label else text)
        return " ".join(parts).strip()

    def _parse_efetch_xml(self, xml_text: str, search_date: str) -> list[StudyRecord]:
        """Parse PubMed efetch XML into normalized StudyRecord objects."""
        root = ET.fromstring(xml_text)
        records: list[StudyRecord] = []

        for pubmed_article in root.findall(".//PubmedArticle"):
            pmid_elem = pubmed_article.find(".//MedlineCitation/PMID")
            if pmid_elem is None or not pmid_elem.text:
                continue
            pmid = pmid_elem.text.strip()

            title_elem = pubmed_article.find(".//Article/ArticleTitle")
            title = "".join(title_elem.itertext()).strip() if title_elem is not None else "Untitled"

            abstract = self._extract_abstract(pubmed_article)
            if not abstract:
                abstract = "No abstract text available in PubMed record."

            pub_year = self._extract_year(pubmed_article)
            pub_types = [
                pt.text.strip()
                for pt in pubmed_article.findall(".//PublicationTypeList/PublicationType")
                if pt.text and pt.text.strip()
            ]

            records.append(
                StudyRecord(
                    record_id=f"PMID:{pmid}",
                    pmid=pmid,
                    source_type="pubmed",
                    title=title,
                    publication_year=pub_year,
                    publication_types=pub_types,
                    abstract=abstract,
                    url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    search_date=search_date,
                )
            )
        return records

    @traceable(name="pubmed_live_search", run_type="retriever")
    def search(
        self,
        query: str,
        max_results: int | None = None,
        recent_years: int | None = None,
    ) -> tuple[list[StudyRecord], str, str]:
        """Search PubMed live and return (records, search_date, recent_definition).

        Returns an empty list (never raises) when PubMed legitimately returns 0 hits.
        """
        cleaned = query.strip()
        if not cleaned:
            raise InvalidInputError("PubMed search query cannot be empty.")

        now = datetime.now(timezone.utc)
        search_date = now.strftime("%Y-%m-%d")
        years_window = recent_years or self.settings.pubmed_recent_years
        min_year = max(2015, now.year - years_window)
        recent_definition = (
            f"Published between {min_year} and {now.year} "
            f"(last {years_window} years from search date {search_date}, respecting >=2015 rule)."
        )

        # Step 1: esearch to get PMIDs
        esearch_params = {
            "db": "pubmed",
            "term": cleaned,
            "retmax": max_results or self.settings.pubmed_max_results,
            "retmode": "json",
            "sort": "relevance",
            "datetype": "pdat",
            "mindate": f"{min_year}/01/01",
            "maxdate": f"{now.year}/12/31",
        }
        esearch_resp = self._get_with_retries(ESEARCH_URL, esearch_params)
        payload = esearch_resp.json()
        pmids: list[str] = payload.get("esearchresult", {}).get("idlist", [])

        if not pmids:
            logger.info("PubMed esearch returned 0 PMIDs for query: %s", cleaned)
            return [], search_date, recent_definition

        # Step 2: efetch to retrieve full abstracts & metadata
        efetch_params = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "xml",
        }
        efetch_resp = self._get_with_retries(EFETCH_URL, efetch_params)
        records = self._parse_efetch_xml(efetch_resp.text, search_date=search_date)
        logger.info("PubMed efetch returned %d parsed articles.", len(records))
        return records, search_date, recent_definition
