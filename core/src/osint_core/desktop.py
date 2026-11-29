"""Local GTK desktop interface using the existing OSINT Core operations."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile

from .analysis import analyze
from .db import audit, connect, create_case, initialize, review
from .graph import export_graph, write_html, write_json
from .importer import import_jsonl
from .learning import exchange

ASSETS = Path(__file__).with_name("ui")
HOME = "osint://core/index.html"


class Workspace:
    def __init__(self, database, demo):
        self.database = database
        self.demo = demo
        initialize(database)

    def handle(self, action, data):
        with closing(connect(self.database)) as conn, conn:
            if action == "cases":
                return [dict(row) for row in conn.execute(
                    "SELECT id,title,description,created_at FROM cases ORDER BY id DESC"
                )]
            if action == "create":
                title = data["title"].strip()
                if not title:
                    raise ValueError("Saisissez un titre de dossier.")
                return create_case(conn, title, data.get("description", "").strip())
            if action == "demo":
                case_id = create_case(conn, "Dossier de démonstration", "Exemple fictif fourni avec OSINT Core")
                import_jsonl(conn, case_id, self.demo, structured=True)
                return case_id

            case_id = int(data["case"])
            if action == "import":
                return import_jsonl(conn, case_id, data["path"], structured=data["structured"] is True)
            if action == "review":
                review(conn, case_id, data["key"], data["status"], data["reviewer"], data.get("note", ""))
                return True

            conn.execute("BEGIN")
            if action == "summary":
                dossier = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
                if dossier is None:
                    raise ValueError("Ce dossier n’existe pas.")
                return {
                    "case": dict(dossier),
                    "audit": audit(conn, case_id), "analysis": analyze(conn, case_id),
                    "sources": [dict(row) for row in conn.execute(
                        """SELECT s.source_key, s.source_type, s.title, s.collected_at, s.sha256,
                           d.filename FROM sources s LEFT JOIN source_documents d ON d.source_id=s.id
                           WHERE s.case_id=? ORDER BY s.id""", (case_id,)
                    )],
                    "imports": [dict(row) for row in conn.execute(
                        "SELECT filename, mode, imported_at, sha256 FROM imports WHERE case_id=? ORDER BY id DESC",
                        (case_id,)
                    )],
                    "graph": export_graph(conn, case_id),
                }
            if action == "export":
                target = Path(data["path"])
                if target.resolve() in {Path(str(self.database.resolve()) + suffix)
                                        for suffix in ("", "-wal", "-shm", "-journal")}:
                    raise ValueError("Sélectionnez un fichier distinct de la base SQLite.")
                graph = export_graph(conn, case_id)
                output = data["format"]
                if output in ("evidence", "hypothesis"):
                    graph = exchange(graph, output)
                with tempfile.TemporaryDirectory(dir=target.parent) as staging:
                    pending = Path(staging) / "export"
                    (write_html if output == "html" else write_json)(graph, pending)
                    pending.chmod(0o600)
                    pending.replace(target)
                return target.name
            raise ValueError("Action inconnue.")


def main(database: Path, demo: Path):
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gio, GLib, Gtk, WebKit2

    window = Gtk.Window(title="OSINT Core")
    window.set_default_size(1280, 850)
    window.connect("destroy", Gtk.main_quit)
    workspace = Workspace(database, demo)
    manager = WebKit2.UserContentManager()
    context = WebKit2.WebContext.new_ephemeral()
    context.get_security_manager().register_uri_scheme_as_secure("osint")
    context.get_security_manager().register_uri_scheme_as_local("osint")
    mime_types = {"index.html": "text/html; charset=utf-8", "style.css": "text/css",
                  "app.js": "text/javascript", "Inter.ttf": "font/ttf"}

    def resource(request):
        filename = request.get_path().removeprefix("/")
        if request.get_uri() != "osint://core/" + filename or filename not in mime_types:
            request.finish_error(GLib.Error("Ressource introuvable"))
            return
        payload = (ASSETS / filename).read_bytes()
        request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(payload)),
                       len(payload), mime_types[filename])

    context.register_uri_scheme("osint", resource)
    view = WebKit2.WebView(web_context=context, user_content_manager=manager)
    settings = view.get_settings()
    settings.set_enable_html5_local_storage(False)
    settings.set_enable_write_console_messages_to_stdout(False)
    settings.set_javascript_can_open_windows_automatically(False)

    def decide_policy(_view, decision, kind):
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION or uri != HOME:
                decision.ignore()
                return True
        return False

    view.connect("decide-policy", decide_policy)
    view.connect("permission-request", lambda _, request: (request.deny(), True)[1])

    def choose_file(action, data):
        save = action == "export"
        picker = Gtk.FileChooserNative.new(
            "Enregistrer l’export" if save else "Choisir un fichier JSONL", window,
            Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,
            "Enregistrer" if save else "Importer", "Annuler",
        )
        if save:
            picker.set_do_overwrite_confirmation(True)
            extension = "html" if data["format"] == "html" else "json"
            picker.set_current_name(f"dossier-{int(data['case'])}-{data['format']}.{extension}")
        else:
            jsonl = Gtk.FileFilter()
            jsonl.set_name("Fichiers JSONL")
            jsonl.add_pattern("*.jsonl")
            picker.add_filter(jsonl)
        try:
            return picker.get_filename() if picker.run() == Gtk.ResponseType.ACCEPT else None
        finally:
            picker.destroy()

    def dispatch(_manager, result):
        if view.get_uri() != HOME:
            return
        request = json.loads(result.get_js_value().to_string())
        answer = {"id": request["id"]}
        try:
            action, data = request["action"], request["data"]
            if action in ("import", "export"):
                if action == "export" and data["format"] not in ("html", "json", "evidence", "hypothesis"):
                    raise ValueError("Format d’export inconnu.")
                data["path"] = choose_file(action, data)
            answer["value"] = None if action in ("import", "export") and not data["path"] else workspace.handle(action, data)
        except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
            answer["error"] = str(exc)
        js = "window.receive(" + json.dumps(answer, ensure_ascii=True) + ");"
        view.evaluate_javascript(js, -1, None, HOME, None, None)

    manager.connect("script-message-received::core", dispatch)
    manager.register_script_message_handler("core")
    window.add(view)
    view.load_uri(HOME)
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Interface de bureau OSINT Core")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--demo", required=True, type=Path)
    args = parser.parse_args()
    main(args.db, args.demo)
