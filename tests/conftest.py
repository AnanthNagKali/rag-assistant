"""Shared test setup. pytest loads this file automatically before running the tests."""

import io
import os
import tempfile
from pathlib import Path

# app/main.py builds an app from environment variables when it's imported. Point it at a
# throwaway folder and switch the LLM off so tests never touch real data or the internet.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="rag-test-")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["LLM_PROVIDER"] = "none"

import docx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"

HANDBOOK = """
Vacation policy. New employees receive 15 paid vacation days per year.
After three years of service this increases to 20 days.

Remote work. Head office staff may work from home two days per week.
Store staff cannot work remotely.

Expenses. Mileage is reimbursed at 55 cents per kilometre.
"""


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, storage_backend="local", llm_provider="none")


@pytest.fixture
def client(settings: Settings):
    # Using TestClient as a context manager runs the app's start-up code (loading stored files).
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    return (FIXTURES / "sample.pdf").read_bytes()


@pytest.fixture
def sample_docx_bytes() -> bytes:
    document = docx.Document()
    document.add_paragraph("Quarterly report for the Deli department.")
    document.add_paragraph("Party platter sales grew 12 percent in the third quarter.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Region"
    table.rows[0].cells[1].text = "Ontario"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
