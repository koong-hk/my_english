"""Grammar lessons stored in the active account's learning database."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import streamlit as st


GRAMMAR_CURRICULUM_REVISION = "5.5"
CURRICULUM_FILE = Path(__file__).with_name("grammar_curriculum.json")


def load_curriculum():
    return json.loads(CURRICULUM_FILE.read_text(encoding="utf-8"))


def initialize_grammar(conn, curriculum=None):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS grammar_lessons (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if curriculum is None:
        curriculum = load_curriculum()
    # Seed only missing IDs in each account. Existing content, including the
    # original modal-perfect lesson and all personalized edits, is immutable here.
    existing_ids = {row[0] for row in conn.execute("SELECT id FROM grammar_lessons")}
    pending = []
    for entry in curriculum["lessons"]:
        if entry["id"] in existing_ids:
            continue
        body = entry.get("body")
        if body is None:
            body = CURRICULUM_FILE.with_name(entry["file"]).read_text(encoding="utf-8")
        pending.append((entry["id"], entry["title"], body))
    conn.executemany("""
        INSERT INTO grammar_lessons (id, title, body) VALUES (?, ?, ?)
        ON CONFLICT(id) DO NOTHING
    """, pending)


def render_curriculum_list(lessons, curriculum):
    """Stable study order, independent of the time a lesson was last edited."""
    st.subheader("문법 커리큘럼")
    indexed = {row["id"]: row for row in lessons}
    known_ids = {entry["id"] for entry in curriculum["lessons"]}
    custom = [row for row in lessons if row["id"] not in known_ids]
    custom_category = "내가 추가한 자료"
    category_options = ["전체", *curriculum["categories"], custom_category]
    control1, control2 = st.columns([1, 2], gap="small")
    with control1:
        category = st.selectbox("문법 분야", category_options, key="grammar_category")
    with control2:
        query = st.text_input("문법 주제 검색", placeholder="예: 관계대명사, 전치사, 가정법", key="grammar_search").strip().casefold()

    def matches(row, group, metadata_title=""):
        return not query or query in f"{row['title']} {group} {metadata_title}".casefold()

    groups = []
    for name in curriculum["categories"]:
        if category not in ("전체", name):
            continue
        entries = [
            indexed[entry["id"]] for entry in curriculum["lessons"]
            if entry["category"] == name and entry["id"] in indexed
            and matches(indexed[entry["id"]], name, entry["title"])
        ]
        if entries:
            groups.append((name, entries))
    if category in ("전체", custom_category):
        items = [row for row in custom if matches(row, custom_category)]
        if items:
            groups.append((custom_category, items))
    st.caption(f"문법 자료 {len(known_ids)}개 · 직접 추가한 자료 {len(custom)}개")
    st.button("새 학습 자료", type="primary", on_click=open_grammar, args=(None, True))
    if not groups:
        st.info("조건에 해당하는 문법 자료가 없습니다.")
        return
    for i, (name, items) in enumerate(groups):
        with st.expander(f"{name} · {len(items)}개", expanded=(i == 0 or bool(query) or category != "전체")):
            for item in items:
                st.button(item["title"], key=f"grammar_open_{item['id']}",
                          use_container_width=True, on_click=open_grammar, args=(item["id"],))


def open_grammar(lesson_id=None, editing=False):
    st.session_state.grammar_lesson_id = lesson_id
    st.session_state.grammar_editing = editing
    st.session_state.pop("grammar_editor_revision", None)


def render_grammar_page(connect):
    st.title("영어 문법")
    selected_id = st.session_state.get("grammar_lesson_id")
    editing = st.session_state.get("grammar_editing", False)

    try:
        curriculum = load_curriculum()
        with closing(connect()) as conn, conn:
            initialize_grammar(conn, curriculum)
            if selected_id:
                lesson = conn.execute("""
                    SELECT id, title, body, revision FROM grammar_lessons WHERE id = ?
                """, (selected_id,)).fetchone()
            elif not editing:
                lessons = conn.execute("""
                    SELECT id, title FROM grammar_lessons
                    ORDER BY updated_at DESC, rowid DESC
                """).fetchall()
    except (sqlite3.Error, OSError, ValueError):
        st.error("문법 자료를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.")
        return

    if message := st.session_state.pop("grammar_message", None):
        st.success(message)

    if selected_id is None and not editing:
        render_curriculum_list(lessons, curriculum)
        return

    if selected_id and lesson is None:
        st.warning("선택한 학습 자료를 찾을 수 없습니다.")
        st.button("목록으로", on_click=open_grammar)
        return

    if not editing:
        st.button("목록으로", on_click=open_grammar)
        st.subheader(lesson["title"])
        entry = next((entry for entry in curriculum["lessons"] if entry["id"] == selected_id), None)
        if entry:
            st.caption(entry["category"])
        st.button("편집", on_click=open_grammar, args=(selected_id, True))
        st.markdown(lesson["body"])
        return

    render_grammar_editor(connect, lesson if selected_id else None)


def render_grammar_editor(connect, lesson):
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
    except sqlite3.Error:
        st.error("저장하지 못했습니다. 입력한 내용은 이 화면에서 다시 저장할 수 있습니다.")
        return

    open_grammar(lesson_id)
    st.session_state.grammar_message = "학습 자료를 저장했습니다."
    st.rerun()
