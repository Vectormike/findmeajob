import json

from findmeajob.tools.jobs.hirify import hirify_jobs


async def test_hirify_maps_search_results():
    payload = {
        "vacancies": [
            {
                "title": "Platform Engineer",
                "company": "Nimbus",
                "slug": "nimbus-platform",
                "url": "https://hirify.me/jobs/nimbus-platform",
                "apply_url": "https://boards.greenhouse.io/nimbus/jobs/1",
                "location": "Remote",
                "description": "<p>Kubernetes</p>",
            }
        ]
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return payload

    class Client:
        async def post(self, url, json=None, headers=None, timeout=None):
            assert headers["Authorization"] == "Bearer test-key"
            return Response()

    found = await hirify_jobs(Client(), "kubernetes", "test-key")
    assert found[0].source == "hirify"
    assert "greenhouse" in found[0].apply_url