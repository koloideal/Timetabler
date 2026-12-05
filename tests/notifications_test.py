from collections.abc import Iterable
from aiogram.types.input_rich_block_voice_note import InputRichBlockVoiceNote
from aiogram.types.input_rich_block_video import InputRichBlockVideo
from aiogram.types.input_rich_block_thinking import InputRichBlockThinking
from aiogram.types.input_rich_block_table import InputRichBlockTable
from aiogram.types.input_rich_block_slideshow import InputRichBlockSlideshow
from aiogram.types.input_rich_block_section_heading import InputRichBlockSectionHeading
from aiogram.types.input_rich_block_pull_quotation import InputRichBlockPullQuotation
from aiogram.types.input_rich_block_preformatted import InputRichBlockPreformatted
from aiogram.types.input_rich_block_photo import InputRichBlockPhoto
from aiogram.types.input_rich_block_paragraph import InputRichBlockParagraph
from aiogram.types.input_rich_block_mathematical_expression import InputRichBlockMathematicalExpression
from aiogram.types.input_rich_block_map import InputRichBlockMap
from aiogram.types.input_rich_block_list import InputRichBlockList
from aiogram.types.input_rich_block_footer import InputRichBlockFooter
from aiogram.types.input_rich_block_expandable_block_quotation import InputRichBlockExpandableBlockQuotation
from aiogram.types.input_rich_block_document import InputRichBlockDocument
from aiogram.types.input_rich_block_divider import InputRichBlockDivider
from aiogram.types.input_rich_block_details import InputRichBlockDetails
from aiogram.types.input_rich_block_collage import InputRichBlockCollage
from aiogram.types.input_rich_block_buttons import InputRichBlockButtons
from aiogram.types.input_rich_block_block_quotation import InputRichBlockBlockQuotation
from aiogram.types.input_rich_block_audio import InputRichBlockAudio
from aiogram.types.input_rich_block_animation import InputRichBlockAnimation
from aiogram.types.input_rich_block_anchor import InputRichBlockAnchor
from datetime import UTC, date, datetime
from typing import Any

from timetabler.application.config import AppConfig
from timetabler.application.models import PublishReport
from timetabler.domain.revisions import LessonDiffFacts, LessonDiffLine, Revision, RevisionStatus
from timetabler.presentation.messages import error_text, revision_report_blocks


def _report(kind: str="edit", **kw) -> PublishReport:
    rev = Revision(
        id=7, for_date=date(2026, 11, 10), weekday=1, header="ШАПКА", content_hash="h",
        group_hashes={}, base_audiences={}, kind=kind, changed_groups=[2124, 3125],
        diff={2124: [LessonDiffLine(1, None, LessonDiffFacts("А", None, None, None), LessonDiffFacts("Б", None, None, None))]} if kind == "edit" else {},
        parent_revision_id=None, status=RevisionStatus.APPROVED, stable_polls=0,
        detected_at=datetime.now(UTC), settled_at=None, published_at=None,
    )
    base: dict[str, Any] = dict(
        revision=rev, seconds=1.5, age_seconds=42, channels=(1, 0), chats=(1, 0),
        users=(8, 1),
    )
    base.update(kw)
    return PublishReport(**base)


def _texts(blocks: Iterable[object]) -> str:
    return " ".join(str(b) for b in blocks)


def test_report_for_new_schedule_has_day_stats_and_composition() -> None:
    blocks = revision_report_blocks(_report("new"), AppConfig())
    text = _texts(blocks)
    assert "Новое расписание" in text and "10.11.2026" in text
    assert "каналов 1, чатов 1, юзеров 8" in text
    assert "ошибок" in text.lower()
    assert "Состав" not in text and "Details" not in text
    assert "📅 День:" in text and "🎓 Группы:" in text and "📬 Доставлено:" in text


def test_report_for_edit_contains_diff() -> None:
    text = _texts(revision_report_blocks(_report("edit"), AppConfig()))
    assert "Расписание обновлено" in text and "Группа 2124" in text


def test_error_text_is_escaped_and_truncated() -> None:
    text = error_text("Ошибка <x>", "<script>" + "я" * 5000)
    assert "&lt;script&gt;" in text and "<script>" not in text
    assert len(text) < 800 and text.endswith("…</code>")
