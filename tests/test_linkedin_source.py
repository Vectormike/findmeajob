from findmeajob.tools.jobs.linkedin import _parse_cards


def test_linkedin_guest_cards_parse():
    html = """
    <li>
      <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/1234567890/">Role</a>
      <h3 class="base-search-card__title">Backend Engineer</h3>
      <h4 class="base-search-card__subtitle">Acme Corp</h4>
      <span class="job-search-card__location">Berlin, Germany (Remote)</span>
    </li>
    """
    found = _parse_cards(html)
    assert len(found) == 1
    assert found[0].company == "Acme Corp"
    assert found[0].apply_route == "linkedin_easy_apply"