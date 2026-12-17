from langgraph.store.memory import InMemoryStore

from findmeajob.agents.tailor import (
    PAGE,
    RoleSkill,
    TailoredCv,
    clean_html,
    fit_brief,
    focused_posting,
    run,
    set_skills,
)
from findmeajob.memory import write_profile
from tests.conftest import POSTING

SAMPLE = """
"
<div class="head"><h1>Ada Lovelace</h1>
<div class="identity"><p>Engineer<br>London<br><a href="https://example.com" onclick="x">site</a></p>
<p class="summary">Builds things.</p></div></div>
<script>alert(1)</script>
<h2>Work Experience</h2>
<div class="role"><p class="role-line"><strong>Engineer</strong><span>Acme</span><span class="when">2020 - 2024</span></p>
<ul><li>Shipped it.</li></ul></div>
<h2>Skills</h2>
<div class="skills"><p><strong>Languages</strong><span>Go, SQL</span></p></div>
"""


def test_cv_html_keeps_the_resume_layout():
    html = clean_html(SAMPLE)
    assert "<script>" not in html and "onclick" not in html
    assert html.startswith('<div class="head">')
    for marker in ('class="identity"', 'class="summary"', 'class="role-line"', 'class="when"', 'class="skills"'):
        assert marker in html
    page = PAGE.format(body=html)
    assert "grid-template-columns: 1.25fr 1fr auto" in page
    assert "Ada Lovelace" in page


def test_cv_html_drops_em_dashes():
    assert clean_html("<li>Built payments—ledgers and settlement — fast.</li>") == (
        "<li>Built payments, ledgers and settlement, fast.</li>"
    )


def test_escaped_newlines_from_the_model_never_reach_the_cv():
    html = clean_html("<h1>Ada</h1>\\n<ul>\\n<li>Built payments\\nat scale</li>\\n</ul>")

    assert "\\" not in html
    assert html == "<h1>Ada</h1><ul><li>Built payments at scale</li></ul>"


def test_skills_list_only_what_the_posting_asks_for():
    skills = [
        RoleSkill(term="Go", category="Languages", evidence="Bujeti"),
        RoleSkill(term="Kafka", category="Messaging & Streaming", evidence="Bujeti"),
        RoleSkill(term="distributed systems", category="Engineering Practices", evidence="Bujeti"),
        RoleSkill(term="Java", category="Languages", evidence="not on CV"),
        RoleSkill(term="kafka", category="Backend", evidence="duplicate"),
    ]
    html = set_skills(
        '<h2>Work Experience</h2><h2>Skills</h2><div class="skills"><p><strong>Design</strong>'
        "<span>Figma</span></p></div><h2>Education</h2>",
        skills,
    )
    assert "Figma" not in html and "Backend" not in html
    assert html.count("<h2>Skills</h2>") == 1
    assert html.index("<h2>Skills</h2>") < html.index("<h2>Education</h2>")
    assert "<strong>Languages</strong><span>Go, Java</span>" in html
    assert "<strong>Messaging &amp; Streaming</strong><span>Kafka</span>" in html
    assert "<strong>Engineering Practices</strong><span>Distributed systems</span>" in html
    assert html.index("Languages") < html.index("Messaging") < html.index("Engineering Practices")


def test_fit_brief_passes_the_judges_ranking():
    brief = fit_brief({"recommendation": "apply", "must_haves_covered": ["Node.js"], "must_haves_missing": ["Kafka"]})
    assert "apply" in brief and "Node.js" in brief and "Kafka" in brief


async def test_tailor_writes_the_cv_in_one_pass(deps):
    store = InMemoryStore()
    await write_profile(store, {"name": "Ada Lovelace", "skills": ["Node.js"]})
    deps.model.answers[TailoredCv] = lambda: TailoredCv(
        requirements=["Node.js", "Kafka"],
        cv_html="<h1>Ada</h1><h2>Education</h2>",
        changes=[],
        gaps=["Kafka"],
        role_skills=[
            RoleSkill(term="Node.js", category="Backend", evidence="Acme"),
            RoleSkill(term="Kafka", category="Messaging & Streaming", evidence="not on CV"),
            RoleSkill(term="Cassandra", category="Databases", evidence="Not on CV"),
        ],
    )
    result = await run(
        {
            "case_id": "c1",
            "posting": POSTING,
            "fit": {"recommendation": "apply", "must_haves_covered": ["Node.js"], "must_haves_missing": ["Kafka"]},
        },
        deps,
        store,
    )
    assert len(deps.model.prompts) == 1
    assert deps.model.copies == [{"reasoning_effort": "high"}]
    assert "Covered must-haves: Node.js" in deps.model.prompts[0]
    assert result["stage"] == "tailored"
    assert "<strong>Databases</strong><span>Cassandra</span>" in result["cv"]["cv_html"]
    assert result["cv"]["gaps"] == ["Kafka", "Cassandra"]


def test_myjobmag_posting_drops_page_navigation():
    posting = {
        "source": "myjobmag",
        "title": "DevOps Engineer",
        "company": "Acme",
        "description": (
            "Login Signup Employers Jobs Career Advice "
            "About the Role\nBuild cloud infrastructure.\nRequirements\nAWS and Kubernetes.\n"
            "Method of Application\nSign up for alerts and view other jobs."
        ),
    }
    text = focused_posting(posting)
    assert "About the Role" in text and "AWS and Kubernetes" in text
    assert "Login Signup" not in text and "Sign up for alerts" not in text
