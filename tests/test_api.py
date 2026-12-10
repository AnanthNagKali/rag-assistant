from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import HANDBOOK


def upload(client, name, data):
    return client.post("/api/documents", files={"file": (name, data)})


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["documents"] == 0
    assert body["llm"] == "none"


def test_home_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Doc Q&amp;A Assistant" in response.text


def test_upload_list_ask_delete(client):
    response = upload(client, "handbook.txt", HANDBOOK.encode())
    assert response.status_code == 201
    assert response.json()["name"] == "handbook.txt"
    assert response.json()["chunks"] >= 1

    assert client.get("/api/documents").json()[0]["name"] == "handbook.txt"

    question = "How many vacation days do new employees get?"
    answer = client.post("/api/ask", json={"question": question})
    body = answer.json()
    assert answer.status_code == 200
    assert body["mode"] == "extractive"  # no LLM configured in tests
    assert "15 paid vacation days" in body["answer"]
    assert body["sources"][0]["source"] == "handbook.txt"

    assert client.delete("/api/documents/handbook.txt").status_code == 200
    assert client.get("/api/documents").json() == []


def test_upload_pdf_and_docx(client, sample_pdf_bytes, sample_docx_bytes):
    assert upload(client, "sample.pdf", sample_pdf_bytes).status_code == 201
    assert upload(client, "report.docx", sample_docx_bytes).status_code == 201

    body = client.post("/api/ask", json={"question": "Where do Zorbian penguins migrate?"}).json()
    assert body["sources"][0]["source"] == "sample.pdf"
    assert body["sources"][0]["page"] == 2


def test_uploading_same_name_replaces_document(client):
    upload(client, "notes.txt", b"The meeting is on Monday.")
    upload(client, "notes.txt", b"The meeting moved to Friday.")
    assert len(client.get("/api/documents").json()) == 1
    body = client.post("/api/ask", json={"question": "When is the meeting?"}).json()
    assert "Friday" in body["answer"]


def test_unsupported_file_type(client):
    response = upload(client, "picture.png", b"\x89PNG\r\n")
    assert response.status_code == 415


def test_empty_file(client):
    assert upload(client, "empty.txt", b"").status_code == 400


def test_file_too_large(settings):
    settings.max_upload_mb = 1
    with TestClient(create_app(settings)) as client:
        response = upload(client, "big.txt", b"a " * (600 * 1024))
    assert response.status_code == 413


def test_path_traversal_is_neutralised(client, settings):
    response = upload(client, "../../evil.txt", b"harmless text")
    assert response.json()["name"] == "evil.txt"
    assert (settings.data_dir / "uploads" / "evil.txt").exists()


def test_question_validation(client):
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
    assert client.post("/api/ask", json={"question": "   "}).status_code == 422
    assert client.post("/api/ask", json={"question": "hi", "top_k": 50}).status_code == 422


def test_ask_with_no_documents(client):
    body = client.post("/api/ask", json={"question": "anything at all?"}).json()
    assert body["mode"] == "no_match"
    assert body["sources"] == []


def test_delete_missing_document(client):
    assert client.delete("/api/documents/nope.txt").status_code == 404


def test_documents_survive_a_restart(settings):
    with TestClient(create_app(settings)) as client:
        upload(client, "handbook.txt", HANDBOOK.encode())

    # A brand-new app (like after a redeploy) re-reads the stored files on start-up.
    with TestClient(create_app(settings)) as client:
        assert [d["name"] for d in client.get("/api/documents").json()] == ["handbook.txt"]
        body = client.post("/api/ask", json={"question": "mileage reimbursement"}).json()
        assert "55 cents" in body["answer"]
