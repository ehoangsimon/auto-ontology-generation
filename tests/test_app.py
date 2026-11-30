"""Drives the Streamlit app through every stop, as an expert would."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ontogen import project

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "ROOT", tmp_path)
    return AppTest.from_file(APP, default_timeout=30).run()


def click(app, label):
    next(b for b in app.button if b.label == label).click()
    app.run()
    assert not app.exception, app.exception
    assert not app.error, [e.value for e in app.error]


def test_whole_flow(app, tmp_path):
    click(app, "Load the demo")
    app.text_input(key="me").set_value("Expert").run()
    # each approval starts the next step: the expert only reviews and approves
    for label in ["Propose the vocabulary", "Approve vocabulary", "Approve the categories"]:
        click(app, label)
    next(t for t in app.text_area).set_value("une formule a un plafond").run()
    click(app, "Preview")
    click(app, "Apply the ticked changes")
    for label in ["Approve model", "Approve", "Publish"]:
        click(app, label)
    assert app.success
    assert (tmp_path / "demo-mediatheque" / "output" / "mediatheque.owl").exists()
    click(app, "Reopen this step")


def test_every_step_has_help(app):
    from ontogen import help
    from ontogen.schema import STAGES
    reviews = [x for x in STAGES if x.endswith("review")] + ["setup", "published"]
    assert all(help.page(x) for x in reviews)
    click(app, "Load the demo")
    assert any(e.label.startswith("How this step works") for e in app.expander)


def test_approval_needs_a_name(app):
    click(app, "Load the demo")
    click(app, "Propose the vocabulary")
    assert next(b for b in app.button if b.label == "Approve vocabulary").disabled


@pytest.mark.parametrize("title,slug,expected", [
    ("Santé collective", "", "sante_collective"),
    ("Mon domaine", "Reporting Fonds 2026 !", "reporting_fonds_2026"),
])
def test_new_project_needs_only_a_title(app, tmp_path, title, slug, expected):
    app.text_input(key="new_title").set_value(title)
    app.text_input(key="new_slug").set_value(slug)
    click(app, "Create")
    p = project.Project.open(expected, tmp_path)
    assert p.state.config.title == title
    assert p.state.config.namespace == f"http://example.org/ontology/{expected}#"
    assert app.subheader[0].value == title


def test_new_project_without_a_title_is_explained(app):
    next(b for b in app.button if b.label == "Create").click()
    app.run()
    assert [e.value for e in app.error] == ["give the project a title"]


def test_a_failing_step_is_shown_and_logged(app, tmp_path):
    click(app, "Load the demo")
    (tmp_path / "demo-mediatheque" / "replay.txt").write_text(str(tmp_path / "nowhere"))
    next(b for b in app.button if b.label == "Propose the vocabulary").click()
    app.run()
    assert any("pas de réponse enregistrée" in e.value for e in app.error)
    log = (tmp_path / "demo-mediatheque" / "run.log").read_text()
    assert "Lecture des documents" in log and "arrêt après" in log
