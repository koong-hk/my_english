"""Grammar lessons stored in the active account's learning database."""

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import streamlit as st


STARTER_ID = "modal-perfect"
STARTER_TITLE = "조동사 must / should / could + have p.p."
STARTER_FILE = Path(__file__).with_name("grammar_modal_perfect.md")


def initialize_grammar(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS grammar_lessons (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if conn.execute("SELECT 1 FROM grammar_lessons WHERE id = ?", (STARTER_ID,)).fetchone() is None:
        conn.execute("""
            INSERT INTO grammar_lessons (id, title, body) VALUES (?, ?, ?)
            ON CONFLICT(id) DO NOTHING
        """, (STARTER_ID, STARTER_TITLE, STARTER_FILE.read_text(encoding="utf-8")))


def open_grammar(lesson_id=None, editing=False):
    st.session_state.grammar_lesson_id = lesson_id
    st.session_state.grammar_editing = editing
    st.session_state.pop("grammar_editor_revision", None)


def render_grammar_page(connect, cloud=None):
    st.title("영어 문법")
    selected_id = st.session_state.get("grammar_lesson_id")
    editing = st.session_state.get("grammar_editing", False)

    try:
        if cloud:
            cloud.put("grammar", STARTER_ID, {"id": STARTER_ID, "title": STARTER_TITLE,
                      "body": STARTER_FILE.read_text(encoding="utf-8"), "revision": 1}, ignore_duplicates=True)
            lesson = cloud.get("grammar", selected_id) if selected_id else None
            lessons = cloud.list("grammar", 1000) if not selected_id and not editing else []
        else:
            with closing(connect()) as conn, conn:
                initialize_grammar(conn)
                lesson = conn.execute("SELECT * FROM grammar_lessons WHERE id=?", (selected_id,)).fetchone() if selected_id else None
                lessons = conn.execute("SELECT id,title FROM grammar_lessons ORDER BY updated_at DESC,rowid DESC").fetchall() if not selected_id and not editing else []
    except (sqlite3.Error, RuntimeError):
        st.error("문법 자료를 불러오지 못했습니다. 저장소 설정과 연결 상태를 확인해 주세요.")
        return

    if message := st.session_state.pop("grammar_message", None):
        st.success(message)

    if selected_id is None and not editing:
        st.subheader("학습 자료 목록")
        st.button("새 학습 자료", type="primary", on_click=open_grammar, args=(None, True))
        for item in lessons:
            st.button(item["title"], key=f"grammar_open_{item['id']}",
                      use_container_width=True, on_click=open_grammar, args=(item["id"],))
        return

    if selected_id and lesson is None:
        st.warning("선택한 학습 자료를 찾을 수 없습니다.")
        st.button("목록으로", on_click=open_grammar)
        return

    if not editing:
        st.button("목록으로", on_click=open_grammar)
        st.subheader(lesson["title"])
        st.button("편집", on_click=open_grammar, args=(selected_id, True))
        st.markdown(lesson["body"])
        return

    render_grammar_editor(connect, lesson if selected_id else None, cloud)


def render_grammar_editor(connect, lesson, cloud=None):
    st.subheader("학습 자료 편집" if lesson else "새 학습 자료")
    st.button("취소", on_click=open_grammar, args=(lesson["id"] if lesson else None,))
    # Keep the revision from the first render so a concurrent edit cannot be overwritten.
    if "grammar_editor_revision" not in st.session_state or "grammar_editor_title" not in st.session_state:
        st.session_state.grammar_editor_revision = lesson["revision"] if lesson else 0
        st.session_state.grammar_editor_title = lesson["title"] if lesson else ""
        st.session_state.grammar_editor_body = lesson["body"] if lesson else ""
    with st.form("grammar_editor"):
        title = st.text_input("제목", max_chars=150, key="grammar_editor_title")
        body = st.text_area("학습 내용", height=360,
                            help="Markdown으로 소제목, 표, 예문을 정리할 수 있습니다.",
                            key="grammar_editor_body")
        save = st.form_submit_button("저장", type="primary")
    if not save:
        return
    if not title.strip() or not body.strip():
        st.warning("제목과 학습 내용을 모두 입력해 주세요.")
        return

    lesson_id = lesson["id"] if lesson else uuid4().hex
    try:
        if cloud:
            saved = cloud.save_grammar(lesson_id, title.strip(), body.strip(), st.session_state.grammar_editor_revision)
            if not saved:
                st.warning("다른 화면에서 이 자료를 수정했습니다. 입력 내용을 복사한 뒤 편집을 다시 열어 주세요.")
                return
        else:
            with closing(connect()) as conn, conn:
                if lesson:
                    result = conn.execute("""
                        UPDATE grammar_lessons SET title = ?, body = ?,
                            revision = revision + 1, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND revision = ?
                    """, (title.strip(), body.strip(), lesson_id, st.session_state.grammar_editor_revision))
                    if result.rowcount == 0:
                        st.warning("다른 화면에서 이 자료를 수정했습니다. 입력한 내용을 복사한 뒤 편집을 다시 열어 주세요.")
                        return
                else:
                    conn.execute("INSERT INTO grammar_lessons (id, title, body) VALUES (?, ?, ?)",
                                 (lesson_id, title.strip(), body.strip()))
    except (sqlite3.Error, RuntimeError):
        st.error("저장하지 못했습니다. 입력한 내용은 이 화면에서 다시 저장할 수 있습니다.")
        return

    open_grammar(lesson_id)
    st.session_state.grammar_message = "학습 자료를 저장했습니다."
    st.rerun()
