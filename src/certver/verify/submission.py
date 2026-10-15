"""Verify one submission: fetch each attachment, extract, assess, decide."""

from collections.abc import Callable

from googleapiclient.errors import HttpError

from certver.cache import ExtractionCache
from certver.models import Assessment, Attachment, Decision, Extraction, Learner
from certver.rules import Rules
from certver.verify.credly import CredlyError, CredlyReader, is_credly
from certver.verify.decide import assess, decide
from certver.verify.media import Media, Unsupported, normalize
from certver.verify.vision import PROMPT_VERSION, ExtractionError, Extractor
from certver.workspace.drive import DriveFile, FileTooLarge

NOT_ACCESSIBLE = {403, 404}
NON_FILE_PROBLEMS = {
    "link": "Link instead of a screenshot or PDF",
    "youtube": "YouTube video instead of a screenshot or PDF",
    "form": "Google Form instead of a screenshot or PDF",
    "unknown": "Unrecognised attachment type",
}


class BudgetExhausted(Exception):
    """The run's model-call limit was reached."""


class Verifier:
    def __init__(
        self,
        fetch: Callable[[str], DriveFile],
        extractor: Extractor,
        cache: ExtractionCache,
        rules: Rules,
        max_calls: int,
        credly: CredlyReader | None = None,
    ) -> None:
        self._fetch = fetch
        self._extractor = extractor
        self._cache = cache
        self._rules = rules
        self._max_calls = max_calls
        self._credly = credly
        self.calls = 0

    def verify(
        self,
        attachments: tuple[Attachment, ...],
        learner: Learner,
        assignment_title: str,
        other_titles: tuple[str, ...] = (),
    ) -> Decision:
        """`other_titles`: the classroom's other assignments, to catch ambiguous titles."""
        expected = [assignment_title, *self._rules.course_aliases.get(assignment_title, [])]
        others = [t for t in other_titles if t != assignment_title]
        assessments = [self._assess(a, learner, expected, others) for a in attachments]
        return decide(assessments, assignment_title, self._rules)

    def _assess(
        self, att: Attachment, learner: Learner, expected: list[str], others: list[str]
    ) -> Assessment:
        if att.kind == "link" and self._credly and is_credly(att.url):
            try:
                extraction = self._credly.read(att.url)
            except CredlyError as exc:
                return Assessment(attachment_title=att.title, problem=f"Credly link: {exc}")
            return assess("Credly badge", extraction, learner, expected, self._rules, others)
        if att.kind != "drive_file" or att.id is None:
            return Assessment(attachment_title=att.title, problem=NON_FILE_PROBLEMS[att.kind])
        try:
            file = self._fetch(att.id)
        except FileTooLarge as exc:
            return Assessment(attachment_title=att.title, problem=str(exc))
        except HttpError as exc:
            if exc.resp.status in NOT_ACCESSIBLE:
                return Assessment(attachment_title=att.title, problem="Attachment not accessible")
            raise

        media = normalize(file.mime_type, file.data)
        if isinstance(media, Unsupported):
            return Assessment(attachment_title=file.name, problem=media.reason)
        try:
            extraction = self._extract(media)
        except ExtractionError as exc:
            return Assessment(attachment_title=file.name, problem=str(exc))
        return assess(file.name, extraction, learner, expected, self._rules, others)

    def _extract(self, media: Media) -> Extraction:
        key = ExtractionCache.key(media.sha256, self._extractor.model, PROMPT_VERSION)
        if cached := self._cache.get(key):
            return cached
        if self.calls >= self._max_calls:
            raise BudgetExhausted(f"reached --max-verifications ({self._max_calls})")
        self.calls += 1
        extraction = self._extractor.extract(media)
        self._cache.put(key, extraction)
        return extraction
