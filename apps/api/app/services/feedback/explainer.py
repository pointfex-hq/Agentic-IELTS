"""LLM explanations for wrong and blank answers (MASTER_CONTEXT §6, §10, §11; L-29).

    explainer = Explainer(llm, model=settings.model_explainer, cache=ResultCache())
    result = explainer.explain(context, lang="en")

* The LLM gets the question, the learner's answer, the correct answer, the evidence quote,
  the transcript window (20 s either side of the evidence) and the Rule Book rule for the
  reason code. Temperature 0.3 (§10). It returns an ``Explanation`` (§6).
* Code checks every reply (``check_explanation``). The reply must say which answer is
  correct ("The correct answer is ...", or the same claim in Bangla), and the real grader
  must accept every answer it calls correct. Every quote of 4+ words must come from the
  transcript window or the task text (P5). Otherwise the reply is thrown away.
* If the LLM is off, fails, or its reply is thrown away, the learner gets
  ``fallback_explanation``: a fixed template with the correct answer, the evidence quote and
  the reason (§11).
* Only replies that pass the checks are cached in ``llm_cache`` (the L-33 ``ResultCache``),
  by question, normalized response, prompt version and language.
* The LLM may only choose the tags §11 gives it; the other tags come from rules in code.

The explainer never decides a mark. ``reason_code`` comes from the grader and is an input (P1).
"""

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cache
from pathlib import Path
from string import Template
from typing import Any, Protocol, get_args
from unicodedata import normalize as unicode_normalize
from uuid import UUID

from pydantic import BaseModel

from app.services.feedback_queue import FeedbackLang
from listening_core.grading.normalize import normalize
from listening_core.grading.numbers import words_to_int
from listening_core.grading.text_match import match_text
from listening_core.llm.client import StructuredLLM
from listening_core.schemas.feedback import ErrorTag, Explanation
from listening_core.schemas.grading import ReasonCode
from listening_core.schemas.question_bank import (
    Evidence,
    Option,
    QuestionType,
    WordLimit,
    is_text_answer,
)
from listening_core.schemas.transcript import Transcript
from listening_core.transcripts import DEFAULT_WINDOW_PAD_S, full_text, get_window

logger = logging.getLogger("app.feedback")

Lang = FeedbackLang  # §11: en (default) or bn
LANGS: tuple[Lang, ...] = get_args(Lang)

TEMPERATURE = 0.3  # §10: explainer 0.3
MAX_TOKENS = 800  # room for 2-4 sentences, also in Bangla
CACHE_TTL = timedelta(days=30)  # published questions never change; the prompt version is in the key
FALLBACK_VERSION = "fallback.v1"
UNAVAILABLE_VERSION = "unavailable.v1"  # answer data could not be read: no template either
MAX_EXPLANATION_CHARS = 1200
MIN_CHECKED_QUOTE_WORDS = 4  # shorter quoted bits are answers or labels, not transcript quotes
MAX_ELIDED_WORDS = 6  # "..." in a quote may leave out at most this many words

LANGUAGE_INSTRUCTIONS: Mapping[Lang, str] = {
    "en": "Language: write in clear, simple English that a B1 learner can follow.",
    "bn": (
        "Language: write why_wrong, where_in_audio and tip in Bangla (Bengali script). Keep "
        "IELTS technical terms in English, for example distractor, paraphrase, signpost, "
        "word limit, plural and spelling. Still write the sentence "
        'The correct answer is "<correct answer>". in English, exactly in that form.'
    ),
}

# The rule an explanation may cite. Quoted from docs/rulebook/grading.md because the API
# image does not ship docs/. A test checks that each quote still appears word for word in
# the Rule Book under its ID.
RULE_BLANK = ("R-GRD-04", "A blank answer scores 0.")
RULE_WORD_LIMIT = (
    "R-GRD-13",
    "If the count is greater than `max_words`, the result is `exceeds_word_limit` and 0 marks, "
    "even if the correct words are inside the response.",
)
RULE_TEXT_MATCH = (
    "R-GRD-20",
    "A text response is correct only if its normalised form equals one item of the accepted set.",
)
RULE_PLURAL = (
    "R-GRD-24",
    "A response that matches an accepted answer except for a plural or singular ending "
    "(`s` or `es`) is `plural_mismatch` and scores 0.",
)
RULE_SPELLING = (
    "R-GRD-25",
    "Spelling must be exactly right. A response within a small edit distance "
    "(Damerau-Levenshtein) of an accepted answer is tagged `spelling_near_miss` and scores 0",
)
RULE_CHOICE = (
    "R-GRD-30",
    "A choice response is converted to upper case and compared with the option keys of the group.",
)
RULE_INVALID_OPTION = (
    "R-GRD-30",
    "A key that is not one of the group's options is `invalid_option` and scores 0.",
)
RULE_MCQ_MULTI = (
    "R-GRD-31",
    "An `mcq_multi` group is graded as a set. Each distinct correct letter among the group's "
    "responses earns 1 mark. The order of the slots does not matter, a repeated letter counts "
    "once, and the group can earn at most `n_correct` marks.",
)
RULE_MATCHING_REUSE = (
    "R-GRD-32",
    "In a `matching` group with `allow_reuse` false, a learner may submit the same letter for "
    "several items, but among the questions that share that letter only the first one (lowest "
    "number) can earn a mark, and only if that letter is its correct answer.",
)

# Rule-based tags from §11. For these reason codes the tag is certain, so it overrides the LLM.
RULE_TAGS: Mapping[ReasonCode, ErrorTag] = {
    ReasonCode.SPELLING_NEAR_MISS: ErrorTag.SPELLING,
    ReasonCode.PLURAL_MISMATCH: ErrorTag.PLURAL,
    ReasonCode.EXCEEDS_WORD_LIMIT: ErrorTag.WORD_LIMIT,
    ReasonCode.BLANK: ErrorTag.BLANK,
}
# §11: the LLM may only return these tags. The others are assigned by rules in code.
LLM_TAGS: frozenset[ErrorTag] = frozenset(
    {
        ErrorTag.DISTRACTOR_TRAP,
        ErrorTag.PARAPHRASE_MISS,
        ErrorTag.MISSED_SIGNPOST,
        ErrorTag.OTHER,
    }
)

# Fallback template per case: (why_wrong, tip). {claim} is "The correct answer is ...".
_FALLBACK: Mapping[str, tuple[str, str]] = {
    "blank": (
        "You left this question blank, so it scores 0. {claim}",
        "Always write an answer: a guess can score, a blank never does.",
    ),
    "wrong": (
        "Your answer {response} does not match what the speaker says. {claim}",
        "Before the audio starts, underline the key words in the question and listen for "
        "words with the same meaning.",
    ),
    "spelling_near_miss": (
        "Your answer {response} is close, but the spelling must be exactly right to score. {claim}",
        "Check the spelling of names and of any word the speaker spells out letter by letter.",
    ),
    "plural_mismatch": (
        "Your answer {response} has the wrong singular or plural form, so it scores 0. {claim}",
        "Listen for whether the speaker means one thing or more than one, and write the "
        "exact form you hear.",
    ),
    "exceeds_word_limit": (
        "Your answer {response} has more words than the instructions allow, so it scores 0. "
        "{claim}",
        "Count your words against the instructions and write only the words that answer "
        "the question.",
    ),
    "invalid_option": (
        "Your answer {response} is not one of the options. {claim}",
        "Write only one of the option letters you are given.",
    ),
    "repeated_letter": (
        "You chose {response} more than once, and a repeated letter counts only once, so this "
        "answer scores 0.{missing} {claim}",
        "When a question asks for more than one letter, choose a different letter for each answer.",
    ),
    "reused_letter": (
        "You also chose {response} for an earlier question. When a letter may be used only "
        "once, only the first question that uses it can score, so this answer scores 0. {claim}",
        "Check whether the instructions let you use a letter more than once before you use "
        "it again.",
    ),
}

_QUOTED_CLAIM = r"\"[^\"\n]+\"|\u201c[^\u201d\n]+\u201d"  # any length: "A (long text) and B (...)"
# A claimed answer: a double-quoted span, or plain text up to the end of the clause
# (7.50 and 1,000 stay whole; the Bangla full stop ends a clause too).
_CLAIM_VALUE = (
    rf"(?P<claim>{_QUOTED_CLAIM}"
    r"|(?:[^\s.,;!?\n।\"\u201c]|[.,](?=\d))(?:[^.,;!?\n।]|[.,](?=\d)){0,119})"
)
# A claim needs a verb or a colon: "the correct answer is X", "সঠিক উত্তর হলো X". The bare
# phrase ("to write the correct answer, ...", "সঠিক উত্তর লিখতে ...") is not a claim, and
# neither is a negated one ("is not X", "\"X\" সঠিক উত্তর নয়").
_BN = "\u0980-\u09ff"  # Bengali block: letters, vowel signs and digits
_BN_CORRECT_ANSWER = rf"(?<![{_BN}])(?:সঠিক|ঠিক)\s*উত্তর(?:টি|টা|গুলো|গুলি)?"
_BN_COPULA = r"(?:হলো|হল|হচ্ছে|ছিল|হবে)"
# নয় (either encoding) or না as a word of its own: শোনা and জানা end in না but are not "no".
_BN_NOT = rf"(?<![{_BN}])(?:ন(?:\u09df|\u09af\u09bc)|না)(?![{_BN}])"
_CLAIMS = (
    # "The correct answer is X", "Correct answer: X", "the right answers are B and D".
    re.compile(
        r"(?<!\w)(?:correct|right)\s+answers?"
        r"(?:\s*:|\s+(?:is|was|are|were|would\s+be|should\s+be|should\s+have\s+been)\b:?)"
        r"(?!\s*(?:not|never)\b)\s*" + _CLAIM_VALUE,
        re.IGNORECASE,
    ),
    # Bangla, answer after: "সঠিক উত্তর হলো X", "সঠিক উত্তর: X", "সঠিক উত্তর \"X\"" (no verb
    # is needed in Bangla, but then only a quoted answer counts).
    re.compile(
        _BN_CORRECT_ANSWER + rf"\s*(?:{_BN_COPULA}\s*:?|:|(?=[\"\u201c]))\s*" + _CLAIM_VALUE
    ),
)
# Answer first: "\"X\" is the correct answer", "X is also correct" (whatever follows: "but
# rare"), "X was the right answer". "is not ..." and "isn't ..." do not match; "X is the
# correct spelling" is not a claim, and "right there" is a place.
_PREDICATE = (
    r"(?:correct|accepted|acceptable|valid|possible|fine|ok|okay|good|perfect|spot\s+on)(?!\w)"
    r"|right(?!\s+(?:there|here|after|before|at|in|on|now|away|next|when|where|from)\b)(?!\w)"
)
_EN_ANSWER_FIRST = (
    r"\s+(?:is|was|are|were|would\s+be|could\s+be|can\s+be|might\s+be)\s+"
    r"(?:(?:also|still|equally)\s+)?"
    r"(?:(?:the|a|an|another)\s+(?:correct|right|possible|acceptable|valid)\s+answers?(?!\w)"
    rf"|(?:{_PREDICATE}))"
)
_BN_ANSWER_FIRST = (
    rf"\s*(?:-?ই|{_BN_COPULA})?\s*{_BN_CORRECT_ANSWER}(?!\s*(?:{_BN_NOT}|ভেবে|মনে\s*কর))"
)
_QUOTED_ANSWER_FIRST = re.compile(
    rf"(?P<claim>{_QUOTED_CLAIM})(?:{_EN_ANSWER_FIRST}|{_BN_ANSWER_FIRST})",
    re.IGNORECASE | re.MULTILINE,
)
# Bangla negates after the value: "সঠিক উত্তর \"X\" নয়" (the correct answer is not X).
_BN_NEGATED_AFTER = re.compile(rf"\s*{_BN_NOT}")
_BN_ENDS_NEGATED = re.compile(rf"(?:^|\s){_BN_NOT}\s*$")
# The learner's belief, "you may have thought ..." / "আপনি হয়তো ভেবেছিলেন ...", reports a
# mistake. The LLM's own hedging ("we can assume", "it seems") does not: it still claims.
_LEARNER = r"\b(?:you|learners?|students?|listeners?|people|many|some)\b"
_BELIEF_VERB = (
    r"(?:think|thinks|thinking|thought|believe[ds]?|believing|assume[ds]?|assuming"
    r"|guess(?:ed|es)?|expect(?:s|ed)?|feel|feels|felt)\b"
)
_BN_LEARNER_BELIEF = rf"(?:আপনি|আপনার|অনেকে|শিক্ষার্থীরা)[^।\n]{{0,40}}?(?:ভেবে|মনে\s*কর)[{_BN}]*"
_LEARNER_BELIEF = re.compile(
    rf"{_LEARNER}(?:\s+[\w']+){{0,3}}?\s+{_BELIEF_VERB}|{_BN_LEARNER_BELIEF}", re.IGNORECASE
)
_REPORTED_BELIEF = re.compile(
    rf"(?:{_LEARNER}(?:\s+[\w']+){{0,3}}?\s+{_BELIEF_VERB}(?:\s+(?:that|the))*"
    rf"|{_BN_LEARNER_BELIEF}[^।\n]{{0,20}}?)\s*$",
    re.IGNORECASE,
)
# The clause rule (``_affirms_a_wrong_answer``). Words that call something right: "correct",
# "is fine", "the answer is", "also works", "gets the mark", "is not wrong", "So is X",
# "সঠিক", "নম্বর পাবেন", "ভুল নয়" ...
_DOUBLE_NEGATIVE = (
    r"(?:\b(?:not|never|hardly|barely|scarcely)|n't)\s+"
    r"(?:(?:be|been|considered|marked|counted|seen)\s+(?:as\s+)?)?"
    r"(?:incorrect|wrong|an?\s+(?:error|mistake))\b"
    r"|\bnothing\s+wrong\b|\bno\s+(?:problem|issue)\s+with\b"
    r"|(?:\b(?:not|never)|n't)\s+(?:lose|cost)\s+(?:you\s+)?(?:(?:a|any|the)\s+)?(?:marks?|points?)\b"
)
_MODIFIER = r"(?:also|still|equally|exactly|just|perfectly|totally|completely|quite|absolutely)"
_AFFIRMS = re.compile(
    r"\b(?:correct|accepted|acceptable|valid|accepts?|allowed)\b"  # not "the instructions allow"
    r"|\b(?:right|correct)\s+answers?\b"
    rf"|(?:\b(?:is|are|was|were|be|been)|['\u2019](?:re|s))\s+(?:{_MODIFIER}\s+){{0,2}}"
    rf"(?:{_PREDICATE})"
    r"|\b(?:can|could|may)\s+(?:(?:also|still|just)\s+)?"
    r"(?:write|put|choose|pick|select|use|enter|give|spell)\b"
    r"|\bmatch(?:es|ed)?\s+the\s+(?:answer\s+)?key\b"
    r"|\b(?:is|are|was|were)\s+(?:also\s+)?(?:in|on)\s+the\s+(?:answer\s+)?key\b"
    r"|\bthe\s+answers?\b(?!\s+key)|\banswers?\s+(?:is|are|was|were)\b"
    rf"|{_DOUBLE_NEGATIVE}"
    r"|\bworks?\b(?!\s+(?:at|in|for|with|on|as)\b)"
    r"|\b(?:gets?|got|earns?|earned|scores?|scored|wins?|receives?|gives?|deserves?|deserved)"
    r"\s+(?:you\s+)?(?:(?:the|a|full|one|1)\s+)?(?:marks?|points?|credit)\b"
    r"|\b(?:also|still)\s+scores?\b|\bscores?\s+(?:too|as\s+well)\b|\bscores?\s*$"
    r"|\b(?:got|had|get|did)\s+(?:it|that|this)\s+right\b|\bcorrectly\b"
    r"|\b(?:also|still|would|will)\s+count\b|\bcounts?\s+(?:too|as\s+well)\b"
    r"|\bmarked\s+(?:as\s+)?right\b"
    r"|\bso\s+(?:is|was|are|were|does|do|would|will)\b"
    rf"|সঠিক|গ্রহণযোগ্য|(?<![{_BN}])ঠিক\s*উত্তর|উত্তর(?:টি|টা)?\s*(?:হলো|হল|:)"
    rf"|(?<![{_BN}])ভুল\s*{_BN_NOT}|গ্রহণ\s*করা\s*হবে|(?<![{_BN}])চলবে"
    rf"|(?<![{_BN}])ঠিক(?![{_BN}])(?!\s*(?:পরে|আগে|তখন|সময়|সেই|যেমন|মতো|কী|কি)(?![{_BN}]))"
    rf"|(?:নম্বর|মার্ক)\s*(?:পাবেন|পাবে|পান|পাওয়া\s*যাবে|দেওয়া\s*হবে)",
    re.IGNORECASE,
)
# ... the learner's answer counts as a wrong answer also when it is not spelled out: "your
# answer", "what you wrote", "you were right", "আপনার উত্তর" ...
_LEARNER_ANSWER = re.compile(
    r"\byour\s+(?:own\s+)?(?:answers?|spelling|version|choice|option|response|guess)\b"
    r"|\bwhat\s+you\s+(?:wrote|write|chose|choose|picked|selected|put|gave|entered)\b"
    r"|\bthe\s+(?:answer|option|word|spelling)\s+you\s+(?:wrote|chose|picked|selected|put|gave)\b"
    r"|\byou(?=(?:\s+(?:were|are|was)|['\u2019]re)\s+(?:(?:also|still|quite|absolutely)\s+)?"
    r"(?:right|correct)\b"
    r"|(?:\s+(?:were|are|was)(?:\s+not|n't)|['\u2019]re\s+not)\s+(?:wrong|incorrect)\b"
    r"|\s+(?:got|had|did)\s+(?:it|that|this)\s+right\b|\s+answered\s+(?:(?:it|that|this)\s+)?correctly\b)"
    rf"|আপনার\s*(?:উত্তর|বানান|লেখা)[{_BN}]*|আপনি\s+যা\s+লিখেছেন",
    re.IGNORECASE,
)
# ... "check that your answer is correct" is advice, not a verdict ...
_HYPOTHETICAL = re.compile(
    r"\b(?:check|checking|make\s+sure|ensure|verify|confirm|whether|if)\s+(?:that\s+)?$",
    re.IGNORECASE,
)
# ... "both are correct" names every answer, the wrong one too, when only one is right ...
_ALL_OF_THEM = re.compile(
    r"\b(?:both|either|any)(?:\s+(?:of\s+(?:them|these|those)|two|names?|spellings?|answers?"
    r"|options?|words?|forms?|versions?|ones?))?"
    r"(?=\s+(?:is|are|was|were|would|will|could|can|may|might|works?|counts?|gets?|scores?)\b)",
    re.IGNORECASE,
)
# ... a reused letter is a correct letter: there, calling the reuse right is the contradiction
# ("choosing B twice is fine"), unless it is asked as a question ("check whether you may") ...
_REUSE = re.compile(
    r"\b(?:twice|again|more\s+than\s+once|re-?us(?:e|es|ed|ing)|repeat(?:s|ed|ing)?"
    r"|second\s+time|same\s+letter)\b",
    re.IGNORECASE,
)
_ASKS_WHETHER = re.compile(
    r"\b(?:whether|if)\s+(?:you|a\s+letter|letters|the\s+instructions)\b[^,;:]*$", re.IGNORECASE
)
# ... option texts named loosely ("Lobby", "the dining room") count by their own words ...
_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "and",
        "or",
        "with",
        "by",
        "from",
        "his",
        "her",
        "their",
        "its",
        "my",
        "your",
        "our",
        "this",
        "that",
        "these",
        "those",
        "is",
        "are",
        "was",
        "were",
        "be",
    }
)
# ... and when the key is a number, any other number named is a wrong one (times excepted) ...
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?:\s*[-\u2013]\s*\d{1,2}:\d{2})?\b")
_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?(?![\w]|[.,]\d)")
_MAX_OPTION_WORDS = 3  # longer options share too many ordinary words to tell them apart
# ... and praise ("well done") says the learner's answer was right.
_PRAISE = re.compile(
    r"\b(?:well\s+done|nicely\s+done|good\s+(?:job|work)|great\s+(?:job|work)|nice\s+work"
    r"|congratulations|bravo)\b|শাবাশ|ভালো\s*করেছেন|চমৎকার",
    re.IGNORECASE,
)
# ... a sentence splits into clauses at its end, at ";" and at contrast words, but an aside
# between a subject and its verb ("X, though rare, is also correct") is cut out first ...
_SENTENCE_END = re.compile(r"(?<!\d)[.!?;\u0964]+|[.!?;\u0964]+(?!\d)|\n")  # not in 7.50
_CONTRAST_WORD = r"(?:but|however|whereas|while|yet|although|though)\b"
_CONTRAST = re.compile(
    rf"\b{_CONTRAST_WORD}|(?<![{_BN}])(?:কিন্তু|তবে|বরং)(?![{_BN}])", re.IGNORECASE
)
_PREDICATE_NEXT = (
    r"(?=\s*(?:is|was|are|were|would|will|could|can|might|may|should|must|also|still|too"
    r"|equally|seems?|sounds?|looks?|appears?|works?|gets?|scores?|counts?|earns?|remains?"
    rf"|{_PREDICATE})\b)"
)
_ASIDE = re.compile(
    rf"(?:,\s*\b{_CONTRAST_WORD}[^,;:.!?()\u0964\u2013\u2014]*,"
    rf"|\(\s*\b{_CONTRAST_WORD}[^()]*\)"
    rf"|[\u2013\u2014]\s*\b{_CONTRAST_WORD}[^\u2013\u2014]*[\u2013\u2014]){_PREDICATE_NEXT}",
    re.IGNORECASE,
)
# ... "It is also correct" after a sentence that named a wrong answer refers back to it ...
_REFERS_BACK = re.compile(
    r"^\W*(?:(?:and|so|then|yes|well|also|still|actually|indeed|now|in\s+fact|of\s+course)\W+)?"
    r"(?:it|that|this|which|they|these|those|both|either)\b"
    rf"|^\W*(?:এটি|এটা|ওটা|সেটা|সেটি|তা)[{_BN}]*",
    re.IGNORECASE,
)
# ... and a mention or an affirmation counts only when it is negated on the spot, with
# nothing but a space, a quote mark or one small word between: "not X", "unlike X", "instead
# of X", "don't write X", "not the correct answer", "X is not ...", "বেঠিক উত্তর", and Bangla's
# negation or belief after the value ("\"X\" সঠিক নয়", "... ভেবে"). "Don't worry, X ..."
# negates the worrying, not X; "is not wrong" and "ভুল নয়" call X right.
_EN_NEGATOR = r"(?:\b(?:not|never|unlike|except)\b|n't\b|\binstead\s+of\b|\brather\s+than\b)"
_SMALL_WORD = (
    r"(?:the|a|an|even|just|only|simply|be|been|write|choose|pick|select|use|put|enter|spell)"
)
_NEGATED_BEFORE = re.compile(
    rf"(?:{_EN_NEGATOR}|\bno\s+longer\b|(?<![{_BN}])বেঠিক)"
    rf"(?:[\s\"'\u201c\u2018]+{_SMALL_WORD}\b)?[\s\"'\u201c\u2018]*$",
    re.IGNORECASE,
)
_NOT_WRONG = r"(?!\s+(?:incorrect|wrong|an?\s+(?:error|mistake))\b)"
_NEGATED_AFTER = re.compile(
    r"^[\s\"'\u201d\u2019]*(?:is|was|are|were)"
    rf"(?:\s+(?:not|never)\b{_NOT_WRONG}|n't\b{_NOT_WRONG}|\s+(?:wrong|incorrect)\b)",
    re.IGNORECASE,
)
_BN_NEGATED_WITHIN = re.compile(rf"{_BN_NOT}|(?<![{_BN}])(?:ভুল|বেঠিক)|ভেবে|মনে\s*কর")
_BN_NOT_WRONG = re.compile(rf"(?<![{_BN}])ভুল\s*{_BN_NOT}")
_CLAUSE_PUNCTUATION = re.compile(r"[,;:\u2013\u2014()]")
# Option letters: "A" and "I" are also English words ("A good way", "I think"). As option
# letters they are followed by a verb or a conjunction ("A is", "A and C") or punctuation.
_OPTION_FOLLOWERS = frozenset(
    {
        "is",
        "was",
        "are",
        "were",
        "would",
        "will",
        "could",
        "can",
        "might",
        "may",
        "seems",
        "sounds",
        "looks",
        "also",
        "too",
        "and",
        "or",
        "as",
        "has",
        "had",
        "matches",
        "means",
        "fits",
        "refers",
        "describes",
        "says",
        "isn't",
        "wasn't",
        "cannot",
        "does",
        "doesn't",
        "then",
        "instead",
        "not",
        "only",
        "alone",
        "works",
        "work",
        "counts",
        "gets",
        "scores",
        "earns",
        "wins",
    }
)
_NEXT_WORD = re.compile(r"\s+([a-z][\w']*)")
# Word-for-word quote checks: case and punctuation are ignored, words are not.
_TOKEN = re.compile(rf"[\w{_BN}]+(?:['\-][\w{_BN}]+)*")
_WORD = re.compile(rf"[\w{_BN}]+(?:['\u2019\-][\w{_BN}]+)*")  # positions in the original text
_ELISION = re.compile(r"\.{3}|\u2026")
_QUOTE = re.compile(r"\"(?P<a>[^\"\n]+)\"|\u201c(?P<b>[^\u201d\n]+)\u201d")
_QUOTE_MARKS = "\"'\u2018\u2019\u201c\u201d "
_OPTION_KEY = re.compile(r"(?<![\w'\u2019])([A-Za-z])(?![\w'\u2019])")
_NOT_AN_OPTION = re.compile(r"\b(?:e\.g|i\.e|a\.m|p\.m)\.", re.IGNORECASE)
_ENDS_PHRASE = re.compile(r"\s*(?:[.,;:!?)]|$)")
_NAMES_AN_OPTION = re.compile(r"\b(?:option|letter|answer|choice|box)\s*$", re.IGNORECASE)


# --------------------------------------------------------------------------- prompt file

_PROMPT_FILE = Path(__file__).with_name("prompts") / "explain.v1.md"
_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<header>.*?)\n---\s*\n(?P<body>.*)\Z", re.DOTALL)
_HEADER_FIELD = re.compile(r"(?m)^(name|version|inputs):\s*(.+?)\s*$")
_USER_MARKER = "<!-- user-prompt -->"


@dataclass(frozen=True)
class PromptFile:
    name: str
    version: int
    inputs: tuple[str, ...]
    system: Template
    user: Template

    @property
    def tag(self) -> str:
        """The ``prompt_version`` stored with each explanation, e.g. ``explain.v1``."""
        return f"{self.name}.v{self.version}"


@cache
def load_prompt() -> PromptFile:
    content = _PROMPT_FILE.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(content)
    if match is None:
        raise ValueError(f"{_PROMPT_FILE.name} must start with front matter")
    header = dict(_HEADER_FIELD.findall(match.group("header")))
    if "name" not in header or not header.get("version", "").isdecimal():
        raise ValueError(f"{_PROMPT_FILE.name} front matter needs a name and a numeric version")
    body = match.group("body")
    if body.count(_USER_MARKER) != 1:
        raise ValueError(f"{_PROMPT_FILE.name} must contain exactly one user-prompt marker")
    system, user = body.split(_USER_MARKER)
    inputs = tuple(item.strip() for item in header.get("inputs", "").split(",") if item.strip())
    return PromptFile(
        header["name"],
        int(header["version"]),
        inputs,
        Template(system.strip()),
        Template(user.strip()),
    )


PROMPT_VERSION = load_prompt().tag


# --------------------------------------------------------------------------- context


@dataclass(frozen=True)
class ExplainContext:
    """One wrong or blank answer of a submitted attempt, with what the explainer needs."""

    question_id: UUID
    question_type: QuestionType
    prompt: Mapping[str, Any]  # questions.prompt: {"label"}, {"stem"} or {"item"}
    instructions: str
    word_limit: WordLimit | None
    options: tuple[Option, ...]
    response: str | None  # the learner's text or option key; None when nothing was saved
    # Text types: the key. Choice types: the correct option keys (mcq_multi: the whole group).
    correct_answers: tuple[str, ...]
    accepted_answers: tuple[str, ...]
    evidence: Evidence
    distractor_note: str | None
    reason_code: ReasonCode
    stored_tags: tuple[str, ...] = ()  # answers.error_tags, once the tagger (L-30) has run
    group_choices: tuple[str, ...] = ()  # choice groups: the letters chosen in the whole group
    transcript: Transcript | None = field(default=None, repr=False)

    @property
    def is_text(self) -> bool:
        return is_text_answer(self.question_type)

    @property
    def normalized_response(self) -> str:
        if not self.response:
            return ""
        return normalize(self.response) if self.is_text else self.response.strip().upper()

    @property
    def reused_letter(self) -> bool:
        """A correct letter that scored 0 because it was also used in another slot.

        mcq_multi counts a repeated letter once (R-GRD-31); matching without reuse credits
        only the first question that uses a letter (R-GRD-32).
        """
        return (
            not self.is_text
            and self.reason_code == ReasonCode.WRONG
            and self.normalized_response in {key.upper() for key in self.correct_answers}
        )

    @property
    def missing_letters(self) -> tuple[str, ...]:
        """Correct letters the learner chose nowhere in the group (unknown: empty)."""
        if not self.group_choices:
            return ()
        chosen = {choice.upper() for choice in self.group_choices}
        return tuple(key for key in self.correct_answers if key.upper() not in chosen)

    @property
    def known_tag(self) -> ErrorTag | None:
        """The tag code can be sure of: the §11 rule for the reason code, else a stored tag."""
        if self.reason_code in RULE_TAGS:
            return RULE_TAGS[self.reason_code]
        for tag in self.stored_tags:
            try:
                return ErrorTag(tag)
            except ValueError:
                continue
        return None

    def window(self) -> Transcript | None:
        """The transcript segments within 20 s of the evidence, or None when there are none."""
        if self.transcript is None:
            return None
        segments = get_window(
            self.transcript, self.evidence.start_s, self.evidence.end_s, DEFAULT_WINDOW_PAD_S
        )
        return self.transcript.model_copy(update={"segments": segments}) if segments else None


@dataclass(frozen=True)
class ExplainResult:
    explanation: Explanation
    lang: Lang  # the language the explanation is written in
    model: str | None  # None for the fallback template
    prompt_version: str  # PROMPT_VERSION, or FALLBACK_VERSION for the template
    fallback_reason: str | None = None  # why the LLM reply was not used


def rulebook_rule(
    reason: ReasonCode, question_type: QuestionType, *, reused_letter: bool = False
) -> tuple[str, str]:
    """``(rule_id, text)`` of the Rule Book rule behind a reason code."""
    match reason:
        case ReasonCode.BLANK:
            return RULE_BLANK
        case ReasonCode.EXCEEDS_WORD_LIMIT:
            return RULE_WORD_LIMIT
        case ReasonCode.PLURAL_MISMATCH:
            return RULE_PLURAL
        case ReasonCode.SPELLING_NEAR_MISS:
            return RULE_SPELLING
        case ReasonCode.INVALID_OPTION:
            return RULE_INVALID_OPTION
    if question_type == QuestionType.MCQ_MULTI:
        return RULE_MCQ_MULTI
    if reused_letter:
        return RULE_MATCHING_REUSE
    return RULE_TEXT_MATCH if is_text_answer(question_type) else RULE_CHOICE


def _context_rule(context: ExplainContext) -> tuple[str, str]:
    return rulebook_rule(
        context.reason_code, context.question_type, reused_letter=context.reused_letter
    )


def marking_note(context: ExplainContext) -> str | None:
    """Why a correct letter scored 0, for the prompt. None for every other answer."""
    if not context.reused_letter:
        return None
    letter = context.normalized_response
    if context.question_type == QuestionType.MCQ_MULTI:
        note = (
            f"The learner chose {letter} more than once. {letter} is one of the correct "
            "letters, but a repeated letter counts only once, so this answer scores 0."
        )
        if context.missing_letters:
            missing = ", ".join(context.missing_letters)
            note += f" Correct letters the learner did not choose: {missing}."
        return note
    return (
        f"The learner also chose {letter} for an earlier question. When a letter may be used "
        "only once, only the first question that uses it can score, so this answer scores 0 "
        f"even though {letter} is its key."
    )


def cache_key(context: ExplainContext, lang: Lang) -> str:
    """Cache input (§11): question, normalized response, prompt version and language.

    Everything else in the prompt that can differ between two learners with the same
    normalized answer is added too, so a cached reply is never shown to a learner it was not
    written for: the reason code, the marking note (it names the correct letters this learner
    missed in the group) and the required error tag (stored tags can differ per answer).
    ``test_cache_key_covers_every_learner_input`` keeps this list complete.
    """
    known_tag = context.known_tag
    return json.dumps(
        [
            "feedback",
            PROMPT_VERSION,
            str(context.question_id),
            context.normalized_response,
            lang,
            context.reason_code.value,
            marking_note(context),
            known_tag.value if known_tag else None,
        ],
        ensure_ascii=False,
    )


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user: str


def render_prompt(context: ExplainContext, lang: Lang) -> RenderedPrompt:
    """System prompt from the file plus the language rule; all learner data goes in ``user``."""
    prompt = load_prompt()
    window = context.window()
    rule_id, rule_text = _context_rule(context)
    known_tag = context.known_tag
    allowed_tags = ", ".join(sorted(tag.value for tag in LLM_TAGS))
    others = [a for a in context.accepted_answers if a not in context.correct_answers]
    user = prompt.user.substitute(
        question_type=context.question_type.value,
        instructions=" ".join(context.instructions.split()),
        word_limit=_word_limit(context.word_limit),
        question=_quoted(question_text(context.prompt)),
        options="\n".join(f"{o.key}: {o.text}" for o in context.options) or "(none)",
        learner_answer=_quoted(context.response) if context.normalized_response else "(blank)",
        reason_code=context.reason_code.value,
        marking_note=marking_note(context) or "(none)",
        correct_answer=display_correct(context),
        accepted_answers=", ".join(_quoted(a) for a in others) or "(none)",
        evidence_time=_time_range(context.evidence),
        evidence_quote=_quoted(context.evidence.quote),
        distractor_note=context.distractor_note or "(none)",
        rulebook=f"{rule_id}: {rule_text}",
        error_tag=known_tag.value if known_tag else f"(none: choose one of {allowed_tags})",
        transcript_window=full_text(window) if window else "",
    )
    return RenderedPrompt(prompt.system.substitute(language=LANGUAGE_INSTRUCTIONS[lang]), user)


def question_text(prompt: Mapping[str, Any]) -> str:
    for key in ("label", "stem", "item"):
        value = prompt.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return json.dumps(prompt, ensure_ascii=False, sort_keys=True)


def display_correct(context: ExplainContext) -> str:
    """The correct answer as the learner should read it: ``"Greenwood"`` or ``B (the gym)``."""
    if context.is_text:
        return " / ".join(f'"{answer}"' for answer in context.correct_answers)
    return _display_letters(context, context.correct_answers)


def _display_letters(context: ExplainContext, keys: Iterable[str]) -> str:
    texts = {option.key.upper(): option.text for option in context.options}
    return " and ".join(
        f"{key} ({texts[key.upper()]})" if texts.get(key.upper()) else key for key in keys
    )


def _claim_sentence(context: ExplainContext) -> str:
    verb = "answers are" if len(context.correct_answers) > 1 else "answer is"
    return f"The correct {verb} {display_correct(context)}."


def _word_limit(limit: WordLimit | None) -> str:
    if limit is None:
        return "(none)"
    words = f"{limit.max_words} word" + ("s" if limit.max_words != 1 else "")
    return f"{words} and/or a number" if limit.allow_number else words


def _quoted(value: str | None) -> str:
    """A JSON string literal, so learner text cannot break out of its line or quotes."""
    return json.dumps(value or "", ensure_ascii=False)


def _mmss(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


def _time_range(evidence: Evidence) -> str:
    return f"{_mmss(evidence.start_s)}-{_mmss(evidence.end_s)}"


# --------------------------------------------------------------------------- post-checks


def check_explanation(explanation: Explanation, context: ExplainContext) -> str | None:
    """Return why an LLM explanation must be discarded, or None when it can be shown."""
    parts = (explanation.why_wrong, explanation.where_in_audio, explanation.tip)
    if any(not part.strip() for part in parts):
        return "empty_field"
    text = "\n".join(parts)  # a claim or quote never runs on into the next field
    if len(text) > MAX_EXPLANATION_CHARS:
        return "too_long"
    claims = find_claims(text, context)
    if not claims:
        return "missing_correct_answer"
    if not all(_claim_matches_key(claim, context) for claim in claims):
        return "contradicts_answer_key"
    if _affirms_a_wrong_answer(text, context):
        return "contradicts_answer_key"
    if not _quotes_allowed(text, context, claims):
        return "quote_not_in_transcript"
    return None


def find_claims(text: str, context: ExplainContext) -> list[str]:
    """The answers ``text`` states to be correct.

    "The correct answer is X" / "সঠিক উত্তর হলো X": a quoted X is always a claim; an unquoted
    one only when it looks like an answer to this question (the learner's own answer, an
    option, or for text questions at most one word longer than the longest accepted answer),
    so "the correct answer is given at 00:41" is not read as the answer "given at 00:41".
    "X is the correct answer" / "X সঠিক উত্তর": X must be quoted or be one of this
    question's possible answers. Negations and reported beliefs are never claims.
    """
    claims: list[str] = []
    for pattern in _CLAIMS:
        for match in pattern.finditer(text):
            claim = match.group("claim").strip()
            if _not_a_claim(text, match) or _BN_ENDS_NEGATED.search(claim):
                continue
            if claim[:1] in '"\u201c' or _looks_like_answer(claim, context):
                claims.append(claim)
    for pattern in (_QUOTED_ANSWER_FIRST, _candidates_first(context)):
        for match in pattern.finditer(text):
            if not _not_a_claim(text, match):
                claims.append(match.group("claim").strip())
    return claims


def _not_a_claim(text: str, match: re.Match[str]) -> bool:
    return bool(
        _REPORTED_BELIEF.search(text, 0, match.start())
        or _BN_NEGATED_AFTER.match(text, match.end())
    )


def _candidates_first(context: ExplainContext) -> re.Pattern[str]:
    """Unquoted "X is the correct answer", for every answer this question could have."""
    if context.is_text:
        values = {context.response or "", *context.correct_answers, *context.accepted_answers}
        alternatives = [_phrase(value) for value in values if value.strip()]
    else:
        keys = [rf"(?-i:{re.escape(option.key.upper())})" for option in context.options]
        texts = [_phrase(option.text) for option in context.options if option.text.strip()]
        alternatives = keys + texts
    if not alternatives:
        return re.compile(r"(?!)")
    either = "|".join(sorted(alternatives, key=len, reverse=True))
    return re.compile(
        rf"(?<![\w\"\u201c])(?P<claim>{either})(?![\w\"\u201d])"
        rf"(?:{_EN_ANSWER_FIRST}|{_BN_ANSWER_FIRST})",
        re.IGNORECASE | re.MULTILINE,
    )


def _phrase(value: str) -> str:
    """``value`` as a regex that allows any spacing between its words."""
    return r"\s+".join(re.escape(word) for word in value.split())


def _looks_like_answer(value: str, context: ExplainContext) -> bool:
    claimed = normalize(value)
    if not claimed:
        return False
    if context.normalized_response and claimed == normalize(context.normalized_response):
        return True
    if not context.is_text:
        return bool(_options_named(value, context))
    answers = (*context.correct_answers, *context.accepted_answers)
    longest = max((len(normalize(answer).split()) for answer in answers), default=1)
    return len(claimed.split()) <= longest + 1


def _options_named(value: str, context: ExplainContext) -> set[str]:
    """The option keys ``value`` names, by letter or by option text."""
    return {key for _, _, key in _option_mentions(value, context)}


def _option_mentions(text: str, context: ExplainContext) -> list[tuple[int, int, str]]:
    """Where ``text`` names an option, as (start, end, key).

    Option texts are found first, longest first, and blanked out, so a letter inside an
    option text ("A small café", "Plan B") is not read as an option letter, and an option text
    inside a longer one ("garden" in "the garden room") is not read as a second option. A
    bare "A" or "I" followed by an ordinary word is the English word, not a letter.
    """
    mentions: list[tuple[int, int, str]] = []
    rest = text
    for option in sorted(context.options, key=lambda option: len(option.text), reverse=True):
        if not option.text.strip():
            continue
        pattern = re.compile(rf"(?<!\w){_phrase(option.text)}(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(rest):
            mentions.append((match.start(), match.end(), option.key.upper()))
        rest = pattern.sub(lambda match: " " * len(match.group(0)), rest)
    keys = {option.key.upper() for option in context.options}
    rest = _blank(_NOT_AN_OPTION, rest)
    for match in _OPTION_KEY.finditer(rest):
        letter = match.group(1)
        if letter.upper() not in keys:
            continue
        if (letter in ("A", "I") or letter.islower()) and not _reads_as_option(rest, match):
            continue
        mentions.append((match.start(), match.end(), letter.upper()))
    return mentions


def _blank(pattern: re.Pattern[str], text: str) -> str:
    """``text`` with every match of ``pattern`` replaced by spaces (positions stay)."""
    return pattern.sub(lambda match: " " * len(match.group(0)), text)


def _reads_as_option(text: str, match: re.Match[str]) -> bool:
    """Whether a single letter names an option. "A" and "I" are also English words ("A good
    way", "I think"), and a lower-case letter rarely means an option. As option letters they
    follow "option", "answer", ... or come before a verb or a conjunction ("a is", "A and C")
    or punctuation."""
    if _NAMES_AN_OPTION.search(text, 0, match.start()):
        return True
    word = _NEXT_WORD.match(text, match.end())
    if word is not None:
        return word.group(1) in _OPTION_FOLLOWERS
    return match.group(1).isupper() or _ENDS_PHRASE.match(text, match.end()) is not None


def _claim_matches_key(claim: str, context: ExplainContext) -> bool:
    claim = claim.strip(_QUOTE_MARKS)
    if context.is_text:
        # The grader decides: the whole claimed answer must be one it would mark correct,
        # within the word limit. "Mrs Greenwood" for the key "Greenwood" is not.
        accepted = (*context.correct_answers, *context.accepted_answers)
        grade = match_text(claim, accepted, context.word_limit, question_id=context.question_id)
        return grade.is_correct
    # Every option the claim names, by letter or by text, must be a correct one:
    # "B (the lobby)" names B and C.
    named = _options_named(claim, context)
    return bool(named) and named <= {key.upper() for key in context.correct_answers}


def _affirms_a_wrong_answer(text: str, context: ExplainContext) -> bool:
    """True when a clause names a known wrong answer and calls it right.

    Free text can state an answer in endless ways, so this is a rule, not a list of
    phrasings. The text is cut into clauses (sentence ends, ";", "but", "however", "কিন্তু",
    ...). A clause is a contradiction when it still holds, after dropping what is negated on
    the spot ("not X", "unlike X", "X is not", "not the correct answer", "\"X\" সঠিক নয়"),
    both a wrong answer (the learner's own, a wrong option, or a quoted value that is not a
    correct answer) and an affirming word ("correct", "the answer is", "is fine", "সঠিক"),
    unless the learner's belief comes straight before them ("you may have thought ...").
    The learner's answer also counts when it is only referred to ("your answer", "what you
    wrote", "you were right"), and so does "both" or "either" when only one answer is right;
    so do unquoted near misses of the key or of the learner's answer as the grader sees them
    ("Grenwood"), other numbers when the key is a number, and the own words of short wrong
    options ("Lobby"). For a reused letter, calling the reuse right is the contradiction.
    An aside between a subject and its verb ("X, though rare, is also correct") is cut out
    before the split; "That is also correct" refers back to the last clause that named an
    answer; praise ("well done") is always a contradiction. Naming the correct answer in the
    same clause excuses nothing ("both X and Y are correct"). Quotes of the transcript or the
    task that could not fill the gap are the speaker's words and are left out. Deliberately
    strict: a false alarm only costs the LLM wording (the fallback is always right), a miss
    would tell the learner a wrong answer is right.
    """
    text = _QUOTE.sub(lambda match: _drop_grounded(match, context), text)
    text = _blank(_NOT_AN_OPTION, text)  # "e.g." is neither a sentence end nor option E
    invented = _invented_answers(text, context)
    previous: list[int] = []  # wrong answers the last clause with an answer in it still named
    reused_before = False  # the last clause spoke of reusing a letter
    for sentence in _SENTENCE_END.split(text):
        sentence = _ASIDE.sub(lambda match: " " * len(match.group(0)), sentence)
        for clause in _CONTRAST.split(sentence):
            if _PRAISE.search(clause):
                return True  # the explanation is only ever for a wrong answer
            mentions = _answer_mentions(clause, context, invented)
            learner = [match.span() for match in _LEARNER_ANSWER.finditer(clause)]
            affirms = [
                match.start()
                for match in _AFFIRMS.finditer(clause)
                if not _negated_affirmation(clause, match)
                and not any(start <= match.start() < end for start, end in learner)
            ]
            wrong = [
                start
                for start, end, is_wrong in mentions
                if is_wrong and not _negated_mention(clause, start, end)
            ]
            if affirms and wrong and not _belief_before(clause, min(*affirms, *wrong)):
                return True
            reuse = context.reused_letter and _REUSE.search(clause) is not None
            refers_to_reuse = reused_before and _REFERS_BACK.search(clause) is not None
            if (
                (reuse or refers_to_reuse)
                and affirms
                and not _ASKS_WHETHER.search(clause, 0, affirms[0])
            ):
                return True  # "Choosing B twice is fine." / "You chose B twice; that is allowed."
            reused_before = reuse
            if affirms and not mentions and previous and _REFERS_BACK.search(clause):
                return True  # "You wrote X. That is also correct."
            if mentions:  # negated ones too: "..., not X. It is also correct, though."
                previous = [start for start, _, is_wrong in mentions if is_wrong]
    return False


def _negated_affirmation(clause: str, match: re.Match[str]) -> bool:
    """Negated on the spot: "not correct", "not the correct answer", "বেঠিক উত্তর", and in
    Bangla after the word, before any comma: "সঠিক নয়"."""
    if _NEGATED_BEFORE.search(clause, 0, match.start()):
        return True
    after = _CLAUSE_PUNCTUATION.split(clause[match.end() :], maxsplit=1)[0]
    return re.search(_BN_NOT, " ".join(_tokens(after)[:2])) is not None


def _negated_mention(clause: str, start: int, end: int) -> bool:
    if _NEGATED_BEFORE.search(clause, 0, start) or _NEGATED_AFTER.search(clause[end:]):
        return True
    # Bangla negates after the value, before any comma: "\"X\" সঠিক নয়", but not "X সঠিক,
    # ভুল নয়" (X is right, not wrong), and "X ভুল নয়" (X is not wrong) calls X right.
    after = _CLAUSE_PUNCTUATION.split(clause[end:], maxsplit=1)[0]
    following = _BN_NOT_WRONG.sub(" ", " ".join(_tokens(after)[:3]))
    return _BN_NEGATED_WITHIN.search(following) is not None


def _belief_before(clause: str, position: int) -> bool:
    """A learner's belief ("you may have thought", "আপনি হয়তো ভেবেছিলেন") straight before
    ``position``, with no comma or colon between them."""
    before = clause[:position]
    beliefs = list(_LEARNER_BELIEF.finditer(before))
    return bool(beliefs) and not re.search(r"[,;:]", before[beliefs[-1].end() :])


def _answer_mentions(
    text: str, context: ExplainContext, invented: Iterable[str]
) -> list[tuple[int, int, bool]]:
    """Where ``text`` names an answer, as (start, end, is_wrong).

    Longest first: "Mrs Greenwood" is one wrong answer, not a wrong "Mrs" plus a correct
    "Greenwood"; the wrong answer "garden" is not found inside the correct "garden room".
    """
    # The learner's answer referred to ("your answer"), unless in advice ("check that your
    # answer ..."); "both"/"either" includes the wrong answer when only one answer is right.
    implied = [
        (match.start(), match.end(), True)
        for match in _LEARNER_ANSWER.finditer(text)
        if not _HYPOTHETICAL.search(text, 0, match.start())
    ]
    if _one_right_answer(context):
        implied += [(match.start(), match.end(), True) for match in _ALL_OF_THEM.finditer(text)]
    if not context.is_text:
        # Options first; a quoted value that names an option is already one of them.
        correct = {key.upper() for key in context.correct_answers}
        options = _option_mentions(text, context)
        rest = text
        for start, end, _ in options:
            rest = rest[:start] + " " * (end - start) + rest[end:]
        others = [(phrase, True) for phrase in invented if not _options_named(phrase, context)]
        named = [(start, end, key not in correct) for start, end, key in options]
        loose = _phrase_mentions(rest, [(word, True) for word in _wrong_option_words(context)])
        return implied + named + _phrase_mentions(rest, others) + loose
    phrases = [(answer, False) for answer in (*context.correct_answers, *context.accepted_answers)]
    phrases += [(phrase, True) for phrase in invented]
    rest = text
    for phrase, _ in phrases:
        if phrase.strip():
            rest = _blank(re.compile(rf"(?<!\w){_phrase(phrase)}(?!\w)", re.IGNORECASE), rest)
    numbers = _other_numbers(rest, context)
    return implied + _phrase_mentions(text, phrases) + _near_variants(rest, context) + numbers


def _other_numbers(text: str, context: ExplainContext) -> list[tuple[int, int, bool]]:
    """When the key is a number, the numbers ``text`` names that the grader would not accept
    ("13", "thirteen"); times ("00:41") are evidence, not answers. ``text`` has the known
    answers blanked out."""
    if not any(_is_number(answer) for answer in context.correct_answers):
        return []
    text = _blank(_TIME, text)
    found = [(match.start(), match.end()) for match in _NUMBER.finditer(text)]
    found += [
        (match.start(), match.end())
        for match in _WORD.finditer(text)
        if (value := words_to_int(match.group(0))) is not None and value >= 10
    ]
    return [
        (start, end, True)
        for start, end in found
        if not _claim_matches_key(text[start:end], context)
    ]


def _is_number(value: str) -> bool:
    value = normalize(value)
    return bool(_NUMBER.fullmatch(value)) or words_to_int(value) is not None


def _wrong_option_words(context: ExplainContext) -> list[str]:
    """Words of short wrong options that no correct option and not the question use: "lobby"
    names C (the lobby), "dining" names A (the dining hall)."""
    correct = {key.upper() for key in context.correct_answers}
    shared = set(_tokens(question_text(context.prompt)))
    owned: dict[str, bool] = {}
    for option in context.options:
        words = [word for word in _tokens(option.text) if word not in _STOPWORDS]
        if option.key.upper() in correct:
            shared.update(words)
        elif 0 < len(words) <= _MAX_OPTION_WORDS:
            owned.update(dict.fromkeys(words, True))
    return [word for word in owned if word not in shared and len(word) >= 3]


def _near_variants(text: str, context: ExplainContext) -> list[tuple[int, int, bool]]:
    """Unquoted spellings the grader would mark wrong but close: a near miss or a plural of
    the key ("Grenwood", "Green wood"), or a variant of the learner's own answer ("Greenfeld").
    ``text`` has the known answers blanked out."""
    accepted = (*context.correct_answers, *context.accepted_answers)
    response = (context.response or "").strip()
    longest = max(len(answer.split()) for answer in (*accepted, response or "x"))
    words = list(_WORD.finditer(text))
    found: list[tuple[int, int, bool]] = []
    for first in range(len(words)):
        for last in range(first, min(first + longest + 1, len(words))):
            start, end = words[first].start(), words[last].end()
            candidate = text[start:end]
            if len(candidate) >= 4 and _close_to(candidate, accepted, response, context):
                found.append((start, end, True))
    return found


def _close_to(
    candidate: str, accepted: tuple[str, ...], response: str, context: ExplainContext
) -> bool:
    def grade(answers: Iterable[str]) -> ReasonCode:
        return match_text(
            candidate, tuple(answers), None, question_id=context.question_id
        ).reason_code

    near = {ReasonCode.SPELLING_NEAR_MISS, ReasonCode.PLURAL_MISMATCH}
    to_key = grade(accepted)
    if to_key == ReasonCode.CORRECT:
        return False
    return to_key in near or (bool(response) and grade([response]) in near | {ReasonCode.CORRECT})


def _one_right_answer(context: ExplainContext) -> bool:
    if context.is_text:
        answers = (*context.correct_answers, *context.accepted_answers)
        return len({normalize(answer) for answer in answers}) == 1
    return len(context.correct_answers) == 1


def _phrase_mentions(text: str, phrases: list[tuple[str, bool]]) -> list[tuple[int, int, bool]]:
    mentions: list[tuple[int, int, bool]] = []
    rest = text
    for phrase, is_wrong in sorted(phrases, key=lambda item: len(item[0]), reverse=True):
        if not phrase.strip():
            continue
        pattern = re.compile(rf"(?<!\w){_phrase(phrase)}(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(rest):
            mentions.append((match.start(), match.end(), is_wrong))
        rest = pattern.sub(lambda match: " " * len(match.group(0)), rest)
    return mentions


def _drop_grounded(match: re.Match[str], context: ExplainContext) -> str:
    """A quote of the transcript or the task is the speaker's words, not a claim, unless it
    could itself be an answer to this question ("Greenfield" in a one-word gap)."""
    quote = (match.group("a") or match.group("b")).strip()
    if not quote or not _is_grounded(quote, context) or _could_be_answer(quote, context):
        return match.group(0)
    return " " * len(match.group(0))


def _could_be_answer(value: str, context: ExplainContext) -> bool:
    """Fits the gap (text questions: within the word limit) or names an option."""
    if not context.is_text:
        return bool(_options_named(value, context))
    if context.word_limit is not None:  # "... AND/OR A NUMBER" allows one more token
        limit = context.word_limit.max_words + (1 if context.word_limit.allow_number else 0)
        return len(value.split()) <= limit
    return _looks_like_answer(value, context)


def _invented_answers(text: str, context: ExplainContext) -> list[str]:
    """Wrong answers the explanation could call right: quoted values that are not a correct
    answer, and (text questions) the learner's own answer."""
    phrases = {
        quote.strip()
        for match in _QUOTE.finditer(text)
        if (quote := match.group("a") or match.group("b")).strip()
        and not _claim_matches_key(quote, context)
    }
    if context.is_text and context.response and not _claim_matches_key(context.response, context):
        phrases.add(context.response.strip(" .,;!?"))
    return sorted(phrase for phrase in phrases if phrase)


def _task_sources(context: ExplainContext) -> list[str]:
    """The task's own text: what may be quoted besides the transcript."""
    values = (
        context.response or "",
        context.evidence.quote,  # the prompt gives it to the LLM to quote
        question_text(context.prompt),
        context.instructions,
        _context_rule(context)[1],
        display_correct(context),
        *(option.text for option in context.options),
        *context.correct_answers,
        *context.accepted_answers,
    )
    return [value for value in values if value]


def _tokens(text: str) -> list[str]:
    folded = unicode_normalize("NFKC", text).casefold().replace("\u2019", "'")
    return _TOKEN.findall(folded)


def _quoted_from(quote: str, source: list[str], *, elided: bool) -> bool:
    """``quote`` appears word for word in ``source`` (tokens). With ``elided``, "..." in the
    quote marks a few words left out (at most ``MAX_ELIDED_WORDS``): each part must appear,
    in order, close to the one before. Without it the whole quote must appear in one piece
    (an ellipsis the speaker's own transcript has, "Greenfield... no", still matches)."""
    if not elided:
        whole = _tokens(quote)
        return bool(whole) and _find(whole, source, 0, len(source)) is not None
    parts = [tokens for part in _ELISION.split(quote) if (tokens := _tokens(part))]
    return bool(parts) and _parts_follow(parts, source, 0, len(source))


def _parts_follow(parts: list[list[str]], source: list[str], start: int, stop: int) -> bool:
    first, rest = parts[0], parts[1:]
    index = _find(first, source, start, stop)
    while index is not None:
        end = index + len(first)
        if not rest or _parts_follow(rest, source, end, end + MAX_ELIDED_WORDS + len(rest[0])):
            return True
        index = _find(first, source, index + 1, stop)
    return False


def _find(part: list[str], source: list[str], start: int, stop: int) -> int | None:
    last = min(stop, len(source)) - len(part)
    return next(
        (index for index in range(start, last + 1) if source[index : index + len(part)] == part),
        None,
    )


def _is_grounded(quote: str, context: ExplainContext) -> bool:
    """Word for word from the transcript window or the task. A quote with a wrong answer in
    it must be copied in one piece: "..." cannot join it to words said elsewhere."""
    elided = not _names_wrong_answer(quote, context)
    window = context.window()
    spoken = " ".join(segment.text for segment in window.segments) if window else ""
    if spoken and _quoted_from(quote, _tokens(spoken), elided=elided):  # no "[00:41] Caller:"
        return True
    return any(
        _quoted_from(quote, _tokens(source), elided=elided) for source in _task_sources(context)
    )


def _names_wrong_answer(text: str, context: ExplainContext) -> bool:
    mentions = _answer_mentions(text, context, _invented_answers(text, context))
    return any(wrong for _, _, wrong in mentions)


def _quotes_allowed(text: str, context: ExplainContext, claims: Iterable[str]) -> bool:
    """Quotes come word for word from the transcript window or the task (P5).

    Checked: every quote of 4+ words, and every quote, however short, that contains a wrong
    answer ("It's Greenfield" must really be in the transcript). Quoted claim values are left
    to the claim check, which already compared them with the answer key.
    """
    claimed = {normalize(claim.strip(_QUOTE_MARKS)) for claim in claims}
    for match in _QUOTE.finditer(text):
        quote = match.group("a") or match.group("b")
        if normalize(quote) in claimed:
            continue
        short = len(quote.split()) < MIN_CHECKED_QUOTE_WORDS
        if short and not _names_wrong_answer(quote, context):
            continue
        if not _is_grounded(quote, context):
            return False
    return True


# --------------------------------------------------------------------------- fallback


def _fallback_case(context: ExplainContext) -> str:
    if not context.normalized_response:
        return "blank"
    if context.reused_letter and context.question_type == QuestionType.MCQ_MULTI:
        return "repeated_letter"
    if context.reused_letter:
        return "reused_letter"
    return context.reason_code.value if context.reason_code.value in _FALLBACK else "wrong"


def fallback_explanation(context: ExplainContext) -> Explanation:
    """Deterministic English template: correct answer, evidence quote and reason (§11)."""
    why, tip = _FALLBACK[_fallback_case(context)]
    missing = context.missing_letters
    where = (
        f"The answer is at {_time_range(context.evidence)} in the recording, where you hear: "
        f'"{context.evidence.quote}"'
    )
    return Explanation(
        why_wrong=why.format(
            response=f'"{(context.response or "").strip()}"',
            claim=_claim_sentence(context),
            missing=f" You did not choose {_display_letters(context, missing)}." if missing else "",
        ),
        where_in_audio=where,
        tip=tip,
        error_tag=context.known_tag or ErrorTag.OTHER,
    )


def unavailable_explanation(reason_code: ReasonCode, stored_tags: Iterable[str]) -> Explanation:
    """Fixed English text for an answer whose stored data cannot be read, so neither the LLM
    nor the fallback template can explain it. The feedback API still returns text for every
    answer (§7); the result page shows the correct answer and the evidence."""
    tag = RULE_TAGS.get(reason_code)
    for stored in stored_tags:
        if tag is None and stored in ErrorTag:
            tag = ErrorTag(stored)
    return Explanation(
        why_wrong="We could not prepare an explanation for this answer.",
        where_in_audio="See the correct answer and the evidence shown with this question.",
        tip="Replay the recording around the evidence and compare what you hear with your answer.",
        error_tag=tag or ErrorTag.OTHER,
    )


# --------------------------------------------------------------------------- explainer


class ResultStore(Protocol):
    """Where checked replies are kept: ``listening_core.llm.cache.ResultCache`` (L-33)."""

    def get_or_set[T: BaseModel](
        self, key: str, producer: Callable[[], T], ttl: timedelta, *, schema: type[T], model: str
    ) -> T: ...


class RejectedExplanationError(Exception):
    """The LLM reply failed ``check_explanation``. Raised inside the cache producer so the
    reply is never stored."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


def _checked(reply: Explanation, context: ExplainContext) -> Explanation:
    problem = check_explanation(reply, context)
    if problem is not None:
        raise RejectedExplanationError(problem)
    return reply


def _final_tag(reply: Explanation, context: ExplainContext) -> Explanation:
    """Rule or stored tag first; otherwise the LLM's tag if §11 lets the LLM choose it."""
    tag = context.known_tag or (reply.error_tag if reply.error_tag in LLM_TAGS else ErrorTag.OTHER)
    return reply if reply.error_tag == tag else reply.model_copy(update={"error_tag": tag})


class Explainer:
    """Explains one answer with the LLM, or with the fallback template when that fails."""

    def __init__(
        self, llm: StructuredLLM | None, *, model: str, cache: ResultStore | None = None
    ) -> None:
        self.llm = llm if model else None  # no LLM_MODEL_EXPLAINER means no LLM calls
        self.model = model
        self.cache = cache

    def explain(self, context: ExplainContext, lang: Lang = "en") -> ExplainResult:
        if lang not in LANGS:
            raise ValueError(f"unsupported feedback language {lang!r}")
        if self.llm is None:
            return self._fallback(context, "llm_disabled")
        if context.window() is None:
            return self._fallback(context, "no_transcript_window")
        try:
            reply = self._reply(self.llm, context, lang)
        except RejectedExplanationError as exc:
            logger.warning(
                "explanation discarded question=%s reason=%s", context.question_id, exc.problem
            )
            return self._fallback(context, exc.problem)
        except Exception as exc:  # learner path: any LLM problem means the fallback (§10)
            logger.warning(
                "explanation llm call failed question=%s error=%s",
                context.question_id,
                type(exc).__name__,
            )
            return self._fallback(context, "llm_error")
        return ExplainResult(_final_tag(reply, context), lang, self.model, PROMPT_VERSION)

    def _reply(self, llm: StructuredLLM, context: ExplainContext, lang: Lang) -> Explanation:
        prompt = render_prompt(context, lang)

        def produce() -> Explanation:
            reply = llm.generate_structured(
                Explanation,
                prompt.system,
                prompt.user,
                model=self.model,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                learner_path=True,
            )
            return _checked(reply, context)  # raises before the cache stores a bad reply

        if self.cache is None:
            return produce()
        reply = self.cache.get_or_set(
            cache_key(context, lang), produce, CACHE_TTL, schema=Explanation, model=self.model
        )
        return _checked(reply, context)  # a reply cached by older code must pass today's checks

    @staticmethod
    def _fallback(context: ExplainContext, reason: str) -> ExplainResult:
        # The template is English only: there is no reviewed Bangla template yet.
        return ExplainResult(fallback_explanation(context), "en", None, FALLBACK_VERSION, reason)
