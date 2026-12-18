from modules import genie_link as gl


def test_no_host_gives_no_url(monkeypatch):
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    assert gl.genie_url() is None
    assert 'class="os-genie off"' in gl.icon_html(None)


def test_spaces_list_when_no_space(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "dbc-1.cloud.databricks.com/")
    monkeypatch.delenv("GENIE_SPACE_ID", raising=False)
    monkeypatch.delenv("GENIE_WORKSPACE_ID", raising=False)
    monkeypatch.setenv("DATABRICKS_WORKSPACE_ID", "123")
    assert gl.genie_url() == "https://dbc-1.cloud.databricks.com/genie?o=123"


def test_space_link(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "https://dbc-1.cloud.databricks.com")
    monkeypatch.setenv("GENIE_SPACE_ID", "01ef")
    monkeypatch.delenv("DATABRICKS_WORKSPACE_ID", raising=False)
    monkeypatch.delenv("GENIE_WORKSPACE_ID", raising=False)
    url = gl.genie_url()
    assert url == "https://dbc-1.cloud.databricks.com/genie/rooms/01ef"
    h = gl.icon_html(url)
    assert 'target="_blank"' in h and "Open the Genie space" in h
