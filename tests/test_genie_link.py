from types import SimpleNamespace as NS

from modules import genie_link as gl


def test_no_host_gives_no_url(monkeypatch):
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    assert gl.genie_url() is None


def test_spaces_list_and_space_links(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "dbc-1.cloud.databricks.com/")
    monkeypatch.delenv("GENIE_SPACE_ID", raising=False)
    monkeypatch.delenv("GENIE_WORKSPACE_ID", raising=False)
    monkeypatch.setenv("DATABRICKS_WORKSPACE_ID", "123")
    assert gl.genie_url() == "https://dbc-1.cloud.databricks.com/genie?o=123"
    assert gl.genie_url("01ef") == "https://dbc-1.cloud.databricks.com/genie/rooms/01ef?o=123"


def _stmt(cols, rows):
    return NS(manifest=NS(schema=NS(columns=[NS(name=c) for c in cols])), result=NS(data_array=rows))


def test_result_frame_types_numbers():
    df = gl.result_frame(_stmt(["month", "sales"], [["2025-01", "10.5"], ["2025-02", "7"]]))
    assert list(df.columns) == ["month", "sales"]
    assert df["sales"].sum() == 17.5 and df["month"].iloc[0] == "2025-01"
    assert gl.result_frame(None) is None


def _msg(**kw):
    base = dict(status="COMPLETED", error=None, attachments=[], conversation_id="c1", message_id="m1", id="m1")
    base.update(kw)
    return NS(**base)


def test_parse_message_text_sql_suggestions():
    atts = [NS(attachment_id="a1", text=None, suggested_questions=None,
               query=NS(query="SELECT 1", title="Sales", description="Total sales by month")),
            NS(attachment_id="a2", text=NS(content="Here you go"), query=None, suggested_questions=None),
            NS(attachment_id="a3", text=None, query=None, suggested_questions=NS(questions=["By region?"]))]
    out = gl.parse_message(_msg(attachments=atts))
    assert out["sql"] == "SELECT 1" and out["attachment_id"] == "a1"
    assert "Total sales by month" in out["text"] and "Here you go" in out["text"]
    assert out["suggested"] == ["By region?"] and out["error"] is None


def test_parse_message_failed():
    assert "FAILED" in gl.parse_message(_msg(status="MessageStatus.FAILED"))["error"]


class _FakeGenie:
    def __init__(self):
        self.calls = []

    def start_conversation_and_wait(self, space, q, timeout=None):
        self.calls.append(("start", space, q))
        att = NS(attachment_id="a1", text=None, suggested_questions=None,
                 query=NS(query="SELECT 1", title=None, description=None))
        return _msg(attachments=[att])

    def create_message_and_wait(self, space, conv, q, timeout=None):
        self.calls.append(("follow", conv, q))
        return _msg(attachments=[NS(attachment_id="t", text=NS(content="ok"), query=None, suggested_questions=None)])

    def get_message_attachment_query_result(self, space, conv, mid, aid):
        return NS(statement_response=_stmt(["n"], [["1"]]))


def test_ask_starts_then_follows_up():
    w = NS(genie=_FakeGenie())
    conv, turn = gl.ask(w, "s1", None, "how many?")
    assert conv == "c1" and turn["df"].iloc[0, 0] == 1
    conv2, turn2 = gl.ask(w, "s1", conv, "and more?")
    assert w.genie.calls[-1] == ("follow", "c1", "and more?") and turn2["text"] == ["ok"]


def test_space_id_from_url_or_id():
    assert gl.space_id_from("https://dbc-1.cloud.databricks.com/genie/rooms/01f0abc?o=1") == "01f0abc"
    assert gl.space_id_from(" 01f0abc ") == "01f0abc"
    assert gl.space_id_from("") == ""


def test_explain_error_hints():
    assert "`genie`" in gl.explain_error("Provided OAuth token does not have required scopes: genie")
    assert "CAN VIEW" in gl.explain_error("PERMISSION_DENIED: 403")
