"""Responsive, clickable monthly calendar independent of Streamlit column styles."""
import calendar
from datetime import date
from pathlib import Path

import streamlit as st
from streamlit.components.v1 import declare_component


def render_month_calendar(year, month, marked_dates, selected, key):
    weeks = [
        [date(year, month, day).isoformat() if day else None for day in week]
        for week in calendar.Calendar(firstweekday=calendar.MONDAY).monthdayscalendar(year, month)
    ]
    component = declare_component(
        "study_calendar", path=str(Path(__file__).resolve().parent / "calendar_frontend")
    )
    event = component(
        weeks=weeks, marked=sorted(marked_dates), selected=selected,
        key=key, default=None,
    )
    if not isinstance(event, dict):
        return None
    picked, token = event.get("date"), event.get("token")
    valid_dates = {day for week in weeks for day in week if day}
    event_key = "calendar_last_event_" + key
    # Ignore the component's previous value on unrelated table / form reruns.
    if picked not in valid_dates or not isinstance(token, str) or not token or token == st.session_state.get(event_key):
        return None
    st.session_state[event_key] = token
    return picked
