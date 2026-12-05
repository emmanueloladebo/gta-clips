"""
Headline learning tests: capturing operator edits, building the compact prompt
block, and distilling a global style guide.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from packages.shared import headline_learning
from packages.shared.models import HeadlineEdit, SystemConfig


@pytest.mark.asyncio
async def test_record_edit_skips_noop_and_stores_real_change(db_session):
    # Unchanged headline -> no learning example recorded.
    await headline_learning.record_headline_edit(
        db_session, clip_id=1, streamer_id=1,
        transcript_excerpt="they argued about trust",
        ai_headline="ENZO LOST IT", user_headline="ENZO LOST IT",
    )
    await db_session.commit()
    stored = (await db_session.execute(select(HeadlineEdit))).scalars().all()
    assert stored == []

    # A real rewrite is captured.
    await headline_learning.record_headline_edit(
        db_session, clip_id=1, streamer_id=1,
        transcript_excerpt="they argued about trust",
        ai_headline="ENZO LOST IT",
        user_headline="NGOZI CALLED ENZO OUT FOR LYING",
        actor="admin",
    )
    await db_session.commit()
    stored = (await db_session.execute(select(HeadlineEdit))).scalars().all()
    assert len(stored) == 1
    assert stored[0].user_headline == "NGOZI CALLED ENZO OUT FOR LYING"
    assert stored[0].ai_headline == "ENZO LOST IT"
    assert stored[0].actor == "admin"


@pytest.mark.asyncio
async def test_capture_edit_for_clip_reflects_headline_change(db_session):
    clip = SimpleNamespace(id=7, candidate_id=None, streamer_id=3, title="OLD", description="")

    unchanged = await headline_learning.capture_edit_for_clip(
        db_session, clip,
        old_headline="SAME", old_caption=None, new_headline="SAME", new_caption=None,
    )
    assert unchanged is False

    changed = await headline_learning.capture_edit_for_clip(
        db_session, clip,
        old_headline="AI DRAFT", old_caption="ai cap",
        new_headline="OPERATOR FINAL", new_caption="operator cap",
        actor="admin",
    )
    assert changed is True
    await db_session.commit()
    edit = (await db_session.execute(
        select(HeadlineEdit).where(HeadlineEdit.clip_id == 7)
    )).scalars().one()
    assert edit.clip_id == 7
    assert edit.streamer_id == 3
    assert edit.ai_headline == "AI DRAFT"
    assert edit.user_headline == "OPERATOR FINAL"
    assert edit.user_caption == "operator cap"


@pytest.mark.asyncio
async def test_build_learning_block_includes_guide_and_examples(db_session):
    db_session.add(SystemConfig(key=headline_learning.STYLE_GUIDE_KEY, value="Keep it punchy and name the speaker."))
    db_session.add(HeadlineEdit(
        clip_id=1, streamer_id=1,
        transcript_excerpt="you never trusted me",
        ai_headline="ENZO AIRED IT OUT",
        user_headline="NGOZI BROKE DOWN ON LIVE",
    ))
    await db_session.commit()

    block = await headline_learning.build_learning_block(db_session)
    assert "HOUSE HEADLINE STYLE" in block
    assert "Keep it punchy and name the speaker." in block
    assert "RECENT OPERATOR EDITS" in block
    assert "NGOZI BROKE DOWN ON LIVE" in block


@pytest.mark.asyncio
async def test_refresh_style_guide_distills_and_marks_edits(db_session):
    min_edits = headline_learning.settings.HEADLINE_STYLE_GUIDE_MIN_EDITS
    for i in range(min_edits):
        db_session.add(HeadlineEdit(
            clip_id=100 + i, streamer_id=1,
            transcript_excerpt=f"excerpt {i}",
            ai_headline=f"AI {i}",
            user_headline=f"FINAL {i}",
            distilled_version=0,
        ))
    await db_session.commit()

    with patch.object(headline_learning, "_distill_via_llm",
                      new=AsyncMock(return_value="Name the speaker. Keep it punchy. No filler.")):
        guide = await headline_learning.refresh_style_guide(db_session)

    assert guide == "Name the speaker. Keep it punchy. No filler."
    stored = (await db_session.execute(
        select(SystemConfig).where(SystemConfig.key == headline_learning.STYLE_GUIDE_KEY)
    )).scalar_one_or_none()
    assert stored is not None and stored.value == guide

    # Consumed edits are versioned so they are not distilled again.
    pending = (await db_session.execute(
        select(HeadlineEdit).where(HeadlineEdit.distilled_version == 0)
    )).scalars().all()
    assert pending == []
