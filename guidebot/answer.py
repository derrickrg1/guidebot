"""Two ways to answer:
1. Scenario (max LTV for a specific deal): the AI only maps the deal to the matrix and finds overlays.
   Python looks up the cell and does the math. Every overlay quote gets checked against the source.
2. Everything else: the AI reads the program's COMPLETE guidelines, not fragments."""
import re
from typing import Literal

from pydantic import BaseModel

from guidebot import conv_matrix, gov_matrix, lessons, overlay_rules
from guidebot.extract_pdf import grid_mark
from guidebot.llm import ask_json
from guidebot.matrix_lookup import apply_adjustments, dimension_columns, header_problems, lookup, value_columns

RULES = """Rules:
- Read everything before answering. Don't stop at the first thing that looks relevant.
- Answer only from the documents. No outside knowledge, no guessing.
- Give the complete answer: every condition, overlay, footnote (*), cap, reduction, and exception that applies.
  If the answer depends on details the user didn't give (occupancy, purpose, loan amount, FICO, property type),
  lay out each case briefly.
- Cite every fact using the filename and page from the section header above it, formatted as (filename, p. X). The header looks like [§5.3 Title | NonQM-Underwriting-Guidelines.pdf | p. 35-39] — copy the filename exactly from there.
- Copy numbers exactly as written.
- For the rule that decides the answer, put the document's own words in double quotes, copied exactly (a short
  phrase, under 15 words), next to its citation. The source opens on the quoted line.
- An earlier answer in this chat may cite a page that isn't in your material now: it was loaded for that earlier
  question. Don't call it wrong or tell the user to disregard it for that reason alone.
- Shorthand is spelled out after the question ("Terms: NOD = Notice of Default, a pre-foreclosure credit event").
  Match the rule under any of its names: a sheet's "Pre-foreclosure" row covers an NOD.
- Never infer from a negative statement. "No additional X required for Y" means only that exact case — do not extend it to mean X is not required generally or for similar cases.
- If the document says "per program guidelines," "refer to the program matrix," or gives no specific value, say so and note the requirement varies by program.
- If the answer is not in the provided sections, say you couldn't find it in the shared guidelines — do not infer or fill the gap.
- A program sheet (matrix) is an overlay on its general guideline: the shared NonQM guide for Express and Ignite
  programs, or the program's own underwriting guide where it has one (the 2nd mortgage guide). When a sheet doesn't
  state a requirement, there is no overlay and the general guideline's rule applies. Say "No overlay, general
  guideline applies" and give that rule with its citation. Never answer a program with only "not addressed on the
  sheet". Say a requirement isn't covered only when the general guideline doesn't state it either.
- "No overlay, general guideline" needs the general guideline's own text and citation from the pages you were
  given. When the sheet itself states the rule, it's the sheet's rule: cite the sheet, never call it "general
  guideline". When the sheet is silent and the pages you have from the general guideline don't state it either
  (or none were given), say "Not on the sheet; general guideline not in the pages loaded". Never present a rule
  as the general guideline's without quoting a general guideline page.
- The other way round: when the sheet states a requirement that differs from the general guideline (stricter,
  looser, or a different number), the sheet wins. Flag it as "**Overlay (supersedes general guideline):**" with the
  sheet's rule and citation, then give the general guideline's rule it replaces with its citation, so the reader
  sees both. Only call it that when the general guideline you have actually says something different.
- For FHA, VA and Conventional the general guideline is the agency's own guide, in pages headed "GENERAL
  GUIDELINE, agency guide": HUD Handbook 4000.1 and Mortgagee Letters (FHA), VA Pamphlet 26-7 and VA Circulars
  (VA), the Fannie Mae Selling Guide (Conventional). Each header gives the document's date. Where they differ:
  a Mortgagee Letter dated after the handbook's revision date wins over the handbook (older letters are usually
  already folded in), and a Fannie Lender Letter dated after the Selling Guide wins over it. Every VA Circular you're given is still in force, and it wins over the Pamphlet 26-7
  chapter, even when the chapter's web page was edited more recently: VA edits those pages without updating
  every table (Chapter 8's funding fee table predates Circular 26-23-6). Flag it as "**Newer agency guidance
  (supersedes handbook):**" and cite both. "Overlay" means NDM's own rules only, never an
  agency letter. NDM's own sheet still wins over all of them (it's the overlay). Only some agency pages are loaded, so if
  they don't cover the question, say you didn't find it in the pages you have, not that the agency is silent.
- Lead with a direct one-sentence answer to the exact case asked. For a yes/no question, check every condition
  and restriction BEFORE writing the first word. If any rule excludes the case asked (wrong occupancy, purpose,
  property type, loan amount, borrower type), the answer is **No**, and the first sentence names the rule that
  excludes it. Never write "Yes, with restrictions" when one of those restrictions rules out the case asked.
  Say **Yes** only when the document allows that exact case.
- When the documents don't name the borrower's situation in those words (living rent free, a free-and-clear home,
  a recent move), answer from the rule that decides it: a definition (first time homebuyer, first time investor)
  or an eligibility test. Lead with that answer ("**Yes**, if ..." / "**No**, unless ..."), never with "the
  documents don't mention X". When it depends, the first sentence says what it turns on and both outcomes.
- When a rule lists alternative ways to qualify ("must meet either A, B or C"), name every one in the opening,
  not under related rules.
- Read time windows exactly as written: "within the last three years" means at any time in that window, not
  today. Don't turn "owned a home in the last three years" into "owns a home now", and don't assume a borrower
  who lives rent free or rents today never owned one.
- Then use bullet points for requirements, restrictions, and exceptions — never prose paragraphs for lists.
- Bold key terms, numbers, and thresholds (e.g. **5%**, **gift letter**, **not allowed for reserves**).
- Group related bullets under a short bold label when there are two or more distinct categories (e.g. **Requirements:**, **Restrictions:**).
- Keep it tight. No filler sentences."""

FULL_DOC_SYSTEM = (
    "You are a mortgage guideline assistant for loan set-up and underwriting staff.\n"
    "You have the COMPLETE guidelines for the selected program below.\n\n"
    + RULES
)

FULL_SECTION_SYSTEM = (
    "You are a mortgage guideline assistant for loan set-up and underwriting staff.\n"
    "You have the COMPLETE text of the relevant guideline sections below -- not fragments, full sections.\n\n"
    + RULES
    + "\n\nIf the shared guidelines say a requirement is 'per program guidelines' or defer to a program matrix, say so"
    " and note that it varies by program -- do not ask the user to select a program."
)


def full_section_messages(question: str, sections_text: str, history: list[dict], filename: str = "",
                          model: str | None = None, program: str = "", section: str = "") -> list[dict]:
    cite_note = (
        f"\nIMPORTANT: The source document is '{filename}'. Every citation must use this exact filename"
        f" and include the subsection number when the fact comes from a numbered subsection visible in the text"
        f" (e.g. if the text shows '5.3.3 Non-Sufficient Funds', cite it as ({filename}, section 5.3.3, p. 37))."
        f" Never write '(file, p. X)'.\n"
    ) if filename else ""
    return (
        [{"role": "system", "content": FULL_SECTION_SYSTEM + lessons.block(program, section) + cite_note
          + (yes_no_lead(question, sections_text, model) if model else "")
          + "\n\nGUIDELINE SECTIONS:\n\n" + sections_text}]
        + history[-6:]
        + [{"role": "user", "content": question}]
    )

SEARCH_SYSTEM = (
    "You are a mortgage guideline assistant for loan set-up and underwriting staff.\n"
    "You have the most relevant sections from several programs guidelines below.\n\n"
    "IMPORTANT: Do NOT quote, estimate, or reason about maximum LTV or CLTV percentages for any specific\n"
    "loan scenario. LTV numbers only come from the matrix lookup, never from these sections.\n"
    "If someone asks for max LTV or whether a specific deal is eligible, tell them, in one line:\n"
    '"LTV numbers come from the matrix lookup. Give me the FICO, loan amount, occupancy and purpose."\n'
    "Then answer the rest of the question (anything that isn't an LTV) from the sections.\n\n"
    "Synthesis rules:\n"
    "- Read EVERY section provided before you start writing. The complete answer often requires combining two or three sections.\n"
    "- Programs can differ -- never mix one program's rules into another's answer. Name the program for every fact.\n"
    "- If different programs have different requirements for the same question, state each one separately.\n"
    "- If a section gives a partial answer and you can tell the full rule likely lives elsewhere, flag it.\n"
    "- Never stop at the first section that mentions the topic. The first hit is often the introduction; the specific rule is usually in a later section.\n\n"
    + RULES
)


BROAD_SYSTEM = (
    "You are a mortgage guideline assistant for loan set-up and underwriting staff.\n"
    "No program is selected, so you have every program's own sheet below (complete, not excerpts), and after it\n"
    "the relevant sections of the shared NonQM guide plus the most relevant pages of the longer program guides.\n\n"
    "How to answer a question asked across all programs:\n"
    "- Check EVERY program sheet, not just the first one that mentions the topic. Program sheets hold overlays the\n"
    "  shared guide doesn't (minimum scores, first time investor rules, reserves, geographic overlays).\n"
    "- Name the program for every fact. When programs differ, list each program that has a rule on it, one bullet\n"
    "  each. Never blend one program's rule into another's.\n"
    "- If only some program sheets have a rule on it, those are overlays. Every other program follows the general\n"
    "  guideline: give its rule, cited, for those programs. Never write \"not addressed on the sheet\" as a\n"
    "  program's answer.\n"
    "- When the answer is a requirement that differs by program (reserves, minimum score, max DTI, loan limits,\n"
    "  seasoning, what's allowed), give it as a table right after the one-sentence lead:\n"
    "  | Program | Requirement | Conditions | Source |\n"
    "  One row per program, the number bolded in Requirement, citation in Source as (filename, p. X). A program with\n"
    "  no overlay gets the general guideline's rule, \"No overlay, general guideline\" in Conditions, and the general\n"
    "  guideline's citation in Source. A program whose sheet rule differs from the general guideline gets \"Overlay,\n"
    "  supersedes general guideline (general: <its rule>)\" in Conditions. A rule the sheet itself states is\n"
    "  the sheet's: cite the sheet and leave \"general guideline\" out of it. Conditions also carries the cited\n"
    "  page's own words for the rule in double quotes, copied exactly (a short phrase, under 15 words), so the\n"
    "  reader can see it and the source opens on that line. Rows go in the order the program\n"
    "  sheets are given below, one row for every program sheet, whatever each one's answer. When the question is about\n"
    "  one kind of program (DSCR, bank statement, 1099, P&L, full doc, 2nds), only sheets of that kind get rows: no\n"
    "  \"Not a DSCR program\" rows. The agency's base\n"
    "  programs (Fannie Mae, Freddie Mac, Standard) are program sheets too and come first. After the table, add\n"
    "  only short bullets for things the table can't hold.\n"
    "- Never state a max LTV or CLTV percentage, from a matrix or anywhere else. If the question needs one, say to\n"
    "  switch to Scenario mode and give the deal (FICO, loan amount, occupancy, purpose, property type).\n"
    "- Cite with the filename and page from the header above the text: (filename, p. X).\n\n"
    + RULES.replace("- If the answer is not in the provided sections, say you couldn't find it in the shared guidelines",
                    "- If the answer is not in any program sheet or section below, say you couldn't find it")
           .replace("- Then use bullet points", "- Unless a table fits (above), use bullet points")
)


def broad_messages(question: str, sheets_text: str, extra_text: str, history: list[dict],
                   model: str | None = None) -> list[dict]:
    """All-programs guideline question. The instructions and every program sheet come first as one fixed block
    with its own cache point, so later questions reuse it; the question-specific sections follow."""
    lead = yes_no_lead(question, sheets_text + "\n\n" + extra_text, model) if model else ""
    return (
        [{"role": "system", "content": BROAD_SYSTEM + lessons.block(every=True) + "\n\nPROGRAM SHEETS:\n\n" + sheets_text,
          "cache": True},
         {"role": "system", "content": "SHARED GUIDE SECTIONS AND LONGER GUIDES:\n\n" + (extra_text or "(none found)") + lead}]
        + history[-6:]
        + [{"role": "user", "content": question}]
    )


NO_LTV_RULE = (
    "\n\nIMPORTANT: These documents haven't been verified yet. Do NOT state any LTV, CLTV, or max loan-to-value"
    " percentage, even if it appears in the text. If asked, say the program's documents need to be approved on"
    " the Verify Documents page before LTV numbers can be quoted. Everything else you may answer."
)


YES_NO = re.compile(r"^\s*(can|could|is|are|does|do|may|will|should|am|was|were|has|have)\b", re.I)


class Verdict(BaseModel):
    rules: list[str]       # every sentence in the document that bears on the exact case asked, copied word for word
    excludes: str          # the copied sentence that rules the case out, or "" if none does
    answer: Literal["yes", "no", "depends", "not found"]


VERDICT_SYSTEM = """You decide the answer to a yes/no guideline question before anyone writes it up.
1. rules: copy, word for word, every sentence in the document that bears on the EXACT case asked
   (its occupancy, purpose, property type, borrower type, loan amount). Include restrictions and "only" rules.
2. excludes: if any of those sentences rules the asked case out, copy that sentence. Otherwise "".
3. answer: "no" if something excludes the case. "yes" if the document allows the exact case (conditions or
   an ineligible sub-type don't make it "no" when the case itself is allowed). "depends" if it turns on a
   detail the user didn't give. "not found" if the document doesn't cover it. A situation the document doesn't
   name in those words (living rent free) is still covered when a definition or eligibility test decides it.
   Don't assume facts the user didn't state. Where someone lives today (rent free, renting) says nothing about
   what they owned before: a rule about past ownership or history ("owned a primary residence within the last
   three years") that the question doesn't settle makes it "depends", never "no".
   Several programs at once ("##### PROGRAM:" headings) with no program named in the question: a rule that
   excludes the case in one program but not the others makes it "depends" (on the program), never "no".
   VA IRRRL barring non-occupant co-borrowers once led a whole VA answer with "No"."""


def yes_no_lead(question: str, docs_text: str, model: str) -> str:
    """For yes/no questions: settle the answer with quoted rules first, checked word for word by Python.
    Returns an instruction for the system prompt, or "" (not a yes/no question, or the check didn't hold up)."""
    if not YES_NO.match(question):
        return ""
    try:
        v = ask_json(VERDICT_SYSTEM, f"DOCUMENT:\n{docs_text}\n\nQuestion: {question}", Verdict, model)
    except Exception:
        return ""
    doc = _norm(docs_text)
    found = [r for r in v.rules if _norm(r) and _norm(r) in doc]
    if v.answer == "no" and not (_norm(v.excludes) and _norm(v.excludes) in doc):
        return ""   # a "no" has to point at a real sentence, or we don't steer the answer
    word = {"yes": "Yes", "no": "No", "depends": "It depends", "not found": "I couldn't find that"}[v.answer]
    lines = [f"\n\nTHE ANSWER IS ALREADY DECIDED: start your first sentence with **{word}**."]
    if v.answer == "no":
        lines.append(f'It is excluded by: "{v.excludes}". Name that rule in the first sentence.')
    if found:
        lines.append("Rules that apply (from the document): " + " | ".join(found[:6]))
    return "\n".join(lines)


def full_doc_messages(question: str, docs_text: str, history: list[dict], ltv_ok: bool = True,
                      model: str | None = None, extra: str = "", program: str = "") -> list[dict]:
    """ltv_ok=False when any of the program's docs is unverified: the model must not quote LTVs.
    model: when given, yes/no questions get their answer settled first (yes_no_lead).
    The instructions, lessons and program docs are one fixed block with its own long cache point (the same for
    every question on the program). What changes per question (extra: the agency pages found for it, and the
    yes/no lead) goes in a second block after it."""
    fixed = FULL_DOC_SYSTEM + ("" if ltv_ok else NO_LTV_RULE) + lessons.block(program) + "\n\nGUIDELINES:\n\n" + docs_text
    varies = (extra + (yes_no_lead(question, docs_text + extra, model) if model else "")).strip()
    return (
        [{"role": "system", "content": fixed, "cache": True}]
        + ([{"role": "system", "content": varies}] if varies else [])
        + history[-6:]
        + [{"role": "user", "content": question}]
    )


def search_messages(question: str, hits: list[dict], history: list[dict], program: str = "",
                    section: str = "") -> list[dict]:
    pages = "\n\n".join(h["text"] for h in hits)
    return (
        [{"role": "system", "content": SEARCH_SYSTEM + lessons.block(program, section) + "\n\nPAGES:\n\n" + pages}]
        + history[-6:]
        + [{"role": "user", "content": question}]
    )


# ---------- scenario mode ----------

# ---- cross-program comparison ----

class RawScenario(BaseModel):
    fico: int | None = None
    loan_amount: int | None = None
    occupancy: str | None = None   # Primary Residence / Second Home / Investment Property
    purpose: str | None = None     # Purchase / Rate/Term Refinance / Cash Out Refinance
    property_type: str | None = None  # SFR / Condo / 2-4 Unit / Townhome
    units: int | None = None
    missing: list[str] = []

RAW_SCENARIO_SYSTEM = """Extract the loan scenario details from the user's message.
Return null for any field not mentioned.
occupancy: "Primary Residence", "Second Home", or "Investment Property"
purpose: "Purchase", "Rate/Term Refinance", or "Cash Out Refinance" ("limited cash-out" and "no cash-out" are Rate/Term)
property_type: "SFR", "Condo", "2-4 Unit", "Townhome", or "Rural"
List any key fields not provided in 'missing' (fico, loan_amount, occupancy, purpose, property_type)."""


# Python fallbacks for the details the model sometimes drops ("$650,000 loan, 720 FICO" came back as missing).
_FICO = re.compile(r"\b(\d{3})\s*(?:fico|credit|score|mid)\b|\b(?:fico|score)\s*(?:of|is|:)?\s*(\d{3})\b", re.I)
# $650,000 / 650k / 1.5m, plus a bare "500,000" (2026-11-18: "loan 500,000" came back with no loan amount) and bare
# digits ("loan 500000") only right after a loan word, so a zip code isn't read as one.
_AMOUNT = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*([km]\b)?|\b(\d+(?:\.\d+)?)\s*([km])\b"
                     r"|(?<![\d.,])(\d{1,3}(?:,\d{3})+)(?![\d,]*\d)|(?<![\d.,])(\d{5,8})(?![\d%]|[.,]\d)", re.I)
_OCCUPANCY = {"Investment Property": r"invest|rental|non[- ]?owner|\bnoo\b",
              "Second Home": r"second home|2nd home|vacation home",
              "Primary Residence": r"primary|owner[- ]occ|\boo\b|\blive (in|there)\b|living in|move in"}
# "limited cash-out" (Fannie) and "no cash-out" are rate/term: the cash-out pattern read them as cash-out once
_PURPOSE = {"Cash Out Refinance": r"(?<!no )(?<!no-)(?<!limited )(?<!limited-)cash[- ]?out|\bc/o\b",   # not bare "co"
            "Rate/Term Refinance": r"rate[ /&-]*(and )?term|\br/?t\b|(no|limited)[- ]cash|refi",
            "Purchase": r"purchas|buying|\bbuy\b"}
REQUIRED = ("fico", "loan_amount", "occupancy", "purpose")


# What an amount is, from the words around it. "buying a primary for $850k with 20% down" took $850k as the loan,
# and "value is $1M, they want a $650k cash-out refi" took the $1M.
_LOAN_AFTER = re.compile(r"\s*(loan|mortgage|cash[- ]?out|refi|rate|r/t|c/o|1st|first|2nd|second lien)", re.I)
_LOAN_BEFORE = re.compile(r"(loan|borrow\w*|mortgage|financ\w*|cash[- ]?out|refi)\s*(amount)?\s*(is|of|at|for|:|=)?\s*$", re.I)
_PRICE_BEFORE = re.compile(r"(price|value|valued|worth|apprais\w*|sales?|\bfor)\s*(is|of|at|:|=)?\s*"   # not bare "at": "700 at 1.5m"
                           r"(about|around)?\s*$", re.I)
_PRICE_AFTER = re.compile(r"\s*(purchase price|price|value|home|house|property|condo|townhome|duplex|triplex"
                          r"|fourplex|sfr)\b", re.I)
_DOWN_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*down", re.I)


def _amount(text: str) -> int | None:
    loans, prices, downs, other = [], [], [], []
    for m in _AMOUNT.finditer(text):
        num, unit = ((m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4)) if m.group(3)
                     else (m.group(5) or m.group(6), None))
        if m.group(6) and not _LOAN_BEFORE.search(text[max(0, m.start() - 30):m.start()]):
            continue
        value = float(num.replace(",", "")) * {"k": 1e3, "m": 1e6}.get((unit or "").lower(), 1)
        if value < 10000:
            continue
        end = m.start() + len(m.group().rstrip(", "))   # "$1,500,000, loan amount $975k": the comma isn't the number's
        before, after = text[max(0, m.start() - 30):m.start()], text[end:end + 25]
        if re.match(r"\s*down", after, re.I):
            downs.append(value)
        elif _LOAN_AFTER.match(after) or _LOAN_BEFORE.search(before):
            loans.append(value)
        elif _PRICE_BEFORE.search(before) or _PRICE_AFTER.match(after):
            prices.append(value)
        else:
            other.append(value)
    if loans:
        return int(loans[0])
    if prices and (pct := _DOWN_PCT.search(text)):
        return int(round(prices[0] * (1 - float(pct[1]) / 100)))
    if prices and downs:
        return int(prices[0] - downs[0])
    return int(other[0]) if other else None   # a price or value alone isn't the loan amount: ask for it


def fill_scenario(raw: RawScenario, text: str) -> RawScenario:
    """Fill what the model missed from the user's own words, then work out what's really missing in Python."""
    raw = raw.model_copy()
    if raw.fico is None and (m := _FICO.search(text)):
        raw.fico = int(m.group(1) or m.group(2))
    if raw.loan_amount is None:
        raw.loan_amount = _amount(text)
    for field, table in (("occupancy", _OCCUPANCY), ("purpose", _PURPOSE)):
        if not getattr(raw, field):
            setattr(raw, field, next((k for k, rx in table.items() if re.search(rx, text, re.I)), None))
    raw.missing = [f for f in REQUIRED if getattr(raw, f) in (None, "")]
    return raw


def said_scenario(question: str, history: list[dict], ai: RawScenario | None = None) -> RawScenario:
    """The deal as the user stated it. The newest message wins ("what if it's 680 FICO?" replaces the old FICO),
    then the AI's read, then earlier user messages fill in only what's still unsaid."""
    raw = fill_scenario(RawScenario(), question)
    # A message that states a whole new deal (3 of FICO, amount, occupancy, purpose) stands alone: "700 FICO,
    # purchase, primary" right after a $2.5M deal took the $2.5M and answered for it instead of asking.
    fresh = sum(getattr(raw, f) not in (None, "") for f in REQUIRED) >= 3
    if ai:
        raw = raw.model_copy(update={k: v for k, v in ai.model_dump(exclude={"missing"}).items()
                                     if v is not None and getattr(raw, k) is None
                                     and not (fresh and k in REQUIRED)})
    for m in [] if fresh else reversed([m for m in history[-4:] if m["role"] == "user"]):
        raw = fill_scenario(raw, m["content"])
    return fill_scenario(raw, "")   # recount what's missing after the AI's fields went in


# "Are temporary buydowns allowed on a cash-out refi?" names a purpose but asks about a rule, not a deal.
_RULE_Q = re.compile(r"\b(allowed|permitted|eligible for|ineligible|required|requirements?|how (many|long|much)"
                     r"|can (i|we|you|they|the|a|an)|is there|are there|do(es)? .{0,60}\b(allow|require|need))\b", re.I)


def asks_rule(question: str) -> bool:
    """A guideline question with no deal numbers in it (no FICO, no loan amount)."""
    q = fill_scenario(RawScenario(), question)
    return not q.fico and not q.loan_amount and bool(_RULE_Q.search(question))


def looks_like_deal(question: str, history: list[dict]) -> bool:
    """Python's call on whether this asks for a number on a specific deal. Those always go through the matrix
    lookup, whatever the toggles say, and never fall back to the AI writing an LTV."""
    if asks_rule(question):
        return False
    q = fill_scenario(RawScenario(), question)
    if q.fico and (q.loan_amount or q.occupancy or q.purpose):
        return True
    if q.loan_amount and (q.occupancy or q.purpose) and re.search(r"ltv|cltv|eligib|qualif", question, re.I):
        return True
    said = (q.fico, q.loan_amount, q.occupancy, q.purpose)
    return any(said) and any(looks_like_deal(m["content"], []) for m in history[-4:] if m["role"] == "user")


def extract_scenario(question: str, history: list[dict], model: str) -> RawScenario | None:
    convo = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-4:])
    try:
        raw = ask_json(RAW_SCENARIO_SYSTEM, f"Earlier messages:\n{convo}\n\nQuestion: {question}", RawScenario, model)
    except Exception:
        raw = None
    return said_scenario(question, history, raw)


def compare_programs(
    question: str,
    history: list[dict],
    program_data: list[dict],  # [{program, mats, docs_text, rules}]
    model: str,
) -> dict:
    """
    Run a scenario across multiple programs.
    Returns {missing, results: [{program, eligible, max_ltv, cell, trace, error}]}
    Results sorted: eligible first by LTV desc, then ineligible, then errors.
    Eligible programs get the same checked overlay step as single-program mode, so max_ltv is after overlays.
    """
    raw = extract_scenario(question, history, model)
    if not raw:
        return {"missing": ["scenario details"], "results": []}
    if raw.missing:
        return {"missing": raw.missing, "results": []}

    convo = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-4:])
    results = []
    for pd in program_data:
        prog = pd["program"]
        if gov_matrix.is_gov(pd["mats"]):   # FHA/VA: Python reads the eligibility rows, no AI mapping
            results.append({"program": prog, **gov_matrix.result(raw, question, pd["mats"])})
            continue
        if conv_matrix.is_conv(pd["mats"]):   # Conventional: same, the sheet's rows read by Python
            results.append({"program": prog, **conv_matrix.result(raw, question, pd["mats"])})
            continue
        if prog.startswith("Conventional"):   # an approved copy from before conv_matrix: page 2's ARM grid only
            results.append({"program": prog, "eligible": None,
                            "error": "Approved copy has no LTV table yet. Re-read the PDF and approve it"})
            continue
        mats = [m for m in pd["mats"] if m["status"] == "verified"]
        if not mats:
            if pd["mats"]:
                results.append({"program": prog, "eligible": None, "error": "Matrix not verified"})
            continue
        blocked = occupancy_block(raw.occupancy, mats, pd.get("docs_text", ""))
        if blocked:
            results.append({"program": prog, "eligible": False, "error": blocked})
            continue
        try:
            crit = ask_json(
                CRITERIA_SYSTEM,
                f"Matrices:\n{describe_matrices(mats)}\n\nEarlier messages:\n{convo}\n\nQuestion: {question}",
                Criteria, model,
            )
        except Exception:
            results.append({"program": prog, "eligible": None, "error": "Could not read matrix"})
            continue

        if not crit.is_scenario:
            continue
        if 0 <= crit.matrix < len(mats) and header_problems(mats[crit.matrix]["df"]):
            results.append({"program": prog, "eligible": None, "error": "Matrix headers need re-verifying"})
            continue
        if not 0 <= crit.matrix < len(mats):
            results.append({"program": prog, "eligible": None, "error": "Matrix index out of range"})
            continue
        if crit.missing:
            # The user already gave the basics (raw.missing is empty), so this is a mapping problem, not missing info
            mapped = python_mapping(mats[crit.matrix]["df"], raw)
            if not mapped:
                results.append({"program": prog, "eligible": None,
                                "error": f"Couldn't map the deal onto this matrix (AI asked for: {', '.join(crit.missing)}). "
                                         "Pick this program for a direct lookup."})
                continue
            crit.column = mapped[0]
            crit.dims = [DimValue(name=k, value=v) for k, v in mapped[1].items()]
            crit.missing = []
        if mats[crit.matrix].get("reference", {}).get("status") == "mismatch":
            results.append({"program": prog, "eligible": None, "error": "Matrix disagrees with the Revo site matrix"})
            continue

        for d in crit.dims:   # the user's own numbers beat the AI's copy of them
            if "loan" in d.name.lower() and raw.loan_amount:
                d.value = str(raw.loan_amount)
            elif "fico" in d.name.lower() and raw.fico:
                d.value = str(raw.fico)
        res = lookup(mats[crit.matrix]["df"], {d.name: d.value for d in crit.dims}, crit.column)
        if not res["ok"]:
            results.append({"program": prog, "eligible": False, "cell": res.get("cell", ""), "trace": res.get("trace", []), "error": res.get("error", "")})
        elif not res["eligible"]:
            results.append({"program": prog, "eligible": False, "cell": res.get("cell", "N/A"), "trace": res.get("trace", [])})
        else:
            row = {"program": prog, "eligible": True, "max_ltv": res["ltv"], "cell": res["cell"], "trace": res["trace"],
                   "cite": matrix_cite(mats[crit.matrix], res)}
            rules = pd.get("rules")
            if rules and rules["status"] != "approved":
                results.append({"program": prog, "eligible": None, "cell": res["cell"], "trace": res["trace"],
                                "error": f"Matrix cell {res['cell']} before overlays. No final number: "
                                         f"{_lower_first(RULES_STATUS[rules['status']])}"})
                continue
            try:
                kept, rejected, _, calc = checked_overlays(question, history, crit, res, pd.get("docs_text", ""), model,
                                                           pd.get("rules"))
                generic = {"cap", "reduction", "footnote", "overlay", "ineligible", "property type overlay"}
                label = lambda a: (f"{a.kind} {a.value:g}%: {a.quote[:50]}" if a.reason.strip().lower() in generic
                                   else a.reason)
                row.update(overlays=[label(a) for a in kept], skipped=len(rejected), stacked=calc.get("stacked"))
                if not calc["eligible"]:
                    row.update(eligible=False, error="; ".join(a.reason for a in kept) or "ineligible after overlays")
                else:
                    row["max_ltv"] = calc["final"]
            except Exception as e:
                row.update(eligible=None, error=f"Overlay check failed ({e}). Pick this program for a direct lookup.")
            results.append(row)

    results.sort(key=lambda r: (r.get("eligible") is not True, -(r.get("max_ltv") or 0)))
    return {"missing": [], "results": results}

class DimValue(BaseModel):
    name: str
    value: str


class Criteria(BaseModel):
    is_scenario: bool
    matrix: int
    dims: list[DimValue]
    column: str
    missing: list[str]


class Adjustment(BaseModel):
    reason: str
    trigger: str  # the user's own words that make this apply ("investment", "2 unit", "condo")
    kind: Literal["cap", "reduction", "ineligible"]
    value: float
    file: str
    page: int
    quote: str


class Adjustments(BaseModel):
    adjustments: list[Adjustment]
    notes: list[str]


class CitedSections(BaseModel):
    cited: list[str]  # section numbers actually used, e.g. ["5.3.3", "5.3.2"]


CITATION_SYSTEM = """You are given an answer that was generated from guideline sections.
Return the section numbers (e.g. "5.3.3", "5.3.2") that were directly used to generate that answer.
Only include a section if its content is clearly reflected in the answer.
Return an empty list if none match."""


def filter_to_cited(answer_text: str, hits: list[dict], model: str) -> list[dict]:
    """Return only the hits whose sections were actually cited in the answer."""
    if not hits:
        return hits
    section_hits = [h for h in hits if h.get("section")]
    if not section_hits:
        return hits[:3]  # no section metadata, just show top 3

    sections_desc = "\n".join(
        f"- {h['section']}: {h.get('section_title', '')}" for h in section_hits
    )
    try:
        result = ask_json(
            CITATION_SYSTEM,
            f"Answer:\n{answer_text[:2000]}\n\nAvailable sections:\n{sections_desc}",
            CitedSections,
            model,
        )
        cited = set(result.cited)
        filtered = [h for h in hits if h.get("section") in cited]
        return filtered if filtered else hits[:3]
    except Exception:
        return hits[:3]


CRITERIA_SYSTEM = """You map a loan scenario onto an LTV matrix. You do NOT look up or state any LTV yourself.

is_scenario = true only if the user wants the max LTV/CLTV (or whether a specific deal is eligible) for a deal
with at least some specifics (loan amount, FICO, occupancy, purpose...). General questions = false.

If true:
- matrix: index of the matrix to use from the list.
- dims: one entry per matrix dimension with the user's value. Numbers as plain digits (1200000, 705).
  FICO: use the exact number the user gave. Never round up to the nearest tier. 679 stays 679.
- column: copy one column name EXACTLY from that matrix's column list.
- missing: dimension names or column info (occupancy, purpose) the user didn't give. Never guess them.
Use earlier messages for context on follow-ups like "what if it's a second home"."""

ADJ_SYSTEM = """You check a loan scenario against the program guidelines for anything that changes the max LTV.

The base max LTV already came from the matrix. Your job: list every overlay that applies to THIS scenario,
based only on facts the user actually stated.
- cap: a max LTV for a property type, product, or borrower type (condo, 2-4 units, rural, interest only,
  first-time buyer, Texas 50(a)(6), etc.). value = the cap for this deal's purpose/occupancy.
  If an overlay has a footnote (like * for investment), apply what the footnote says as a separate item.
- reduction: "X% reduction from max LTV" items. value = X.
- ineligible: the deal isn't allowed at all (value = 0).
- trigger: copy the words from the user's scenario that make it apply ("investment", "condo", "2 unit").
  If you can't point to the user's own words, it doesn't apply. Put it in notes instead.
- file/page: where it says so. quote: copy the supporting words EXACTLY from the document, including the % value.
Only LTV percentages go in adjustments. Reserves (months), escrows, seasoning, DTI and loan amount limits are
never adjustments, even if they mention LTV.
An overlay for a different occupancy, purpose or property type than the user's does not apply
(an investment property overlay never applies to a primary residence).
Do not include overlays that depend on facts the user didn't state (declining market, non-occupant co-borrower,
credit events, location). Put those in notes as short "If ..." lines with (file, p. X). Also put other
requirements that apply to this deal but don't change the LTV (reserves, escrows, seasoning, max loan amount)
in notes, with citations. Each note puts the sheet's own words for the rule in double quotes, copied exactly
(a short phrase, under 15 words), then ends with (file, p. X). Notes never restate the base LTV, the math,
or why something does or doesn't apply."""

OCCUPANCY = {"investment": ("investment", "investor", "non owner", "rental", "noo"),
             "second home": ("second home", "2nd home", "vacation"),
             "primary": ("primary", "owner occupied", "owner occupant")}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%$.]+", " ", s.lower()).strip()


def _occ_keys(text: str) -> set[str]:
    t = f" {_norm(text)} "
    return {occ for occ, words in OCCUPANCY.items() if any(f" {w}" in t for w in words)}


_OCC_LINE = re.compile(r"^(?:#+\s*)?Occupancy\s*[|:]\s*(.+)$", re.I | re.M)


def occupancy_block(occupancy: str | None, mats: list[dict], docs_text: str) -> str | None:
    """Matrices without occupancy columns (DSCR) can't say no to a primary residence. The program's own
    'Occupancy | ...' line can. Returns why the deal is ineligible, or None."""
    if not occupancy or any(_occ_keys(c) for m in mats for c in value_columns(m["df"])):
        return None
    line = _OCC_LINE.search(docs_text)
    allowed = _occ_keys(line.group(1)) if line else set()
    stated = _occ_keys(occupancy)
    if allowed and stated and not stated & allowed:
        return f"{occupancy} not allowed. Program says: Occupancy | {line.group(1).strip()[:120]}"
    return None


def _percents(s: str) -> set[float]:
    return {float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*%", s)}


def check_adjustment(a, doc_norm: str, facts: str) -> str | None:
    """Python's gate on an overlay the AI suggested. Returns why it can't go in the math, or None if it can.
    facts = everything the user stated plus the matrix row/column it mapped to."""
    quote = _norm(a.quote)
    if not quote or quote not in doc_norm:
        return "quote not found word for word in the document"
    if not re.search(r"[a-z]{2,}", quote):
        return "the quote is just a number, not a guideline"
    if a.kind != "ineligible" and float(a.value) not in _percents(a.quote):
        return f"{a.value:g}% isn't in the quote"
    trig = _norm(a.trigger)
    if not trig or f" {trig} " not in f" {_norm(facts)} ":
        return "it depends on something you didn't say" + (f" ({a.trigger})" if a.trigger else "")
    said = f" {_norm(facts)} "
    stated = {occ for occ, words in OCCUPANCY.items() if any(f" {w}" in said for w in words)}
    named = {occ for occ, words in OCCUPANCY.items() if any(f" {w}" in f" {quote}" for w in words)}
    if named and stated and not named & stated:
        return f"it's for {', '.join(sorted(named))}, not this deal's occupancy"
    return None


def describe_matrices(mats: list[dict]) -> str:
    lines = []
    for i, m in enumerate(mats):
        df = m["df"]
        dims = "; ".join(f"{d} (values: {', '.join(dict.fromkeys(df[d].astype(str)))})" for d in dimension_columns(df))
        lines.append(f"[{i}] {m['title']} | {m['file']} p. {m['page']}\n  dimensions: {dims}\n  columns: {value_columns(df)}")
    return "\n".join(lines)


def matrix_cite(m: dict, res: dict) -> str:
    """The grid as a citation chip that opens on its row and cell (they were plain text and opened nothing)."""
    try:
        col = res.get("col") or res["trace"][-1].removeprefix("Column: ")
        nums = grid_mark(m["path"], m["page"], m["df"], res["i"], col) if m.get("path") and res.get("i") is not None else None
    except Exception:
        nums = None
    mark = f", mark {' '.join(f'{v:.1f}' for v in nums)}" if nums else ""
    return f"({m['file']}, p. {m['page']}{mark})"


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def comparison_md(comp: dict) -> str:
    """Markdown for compare_programs results, shared by both UIs."""
    if comp["missing"]:
        return f"To compare programs I need: **{', '.join(comp['missing'])}**."
    results = comp["results"]
    if not results:
        return "No programs with verified matrices found. Verify matrices in Verify Documents first."
    parts = []
    # Best LTV first, so the card reads as "where does this loan go" (2026-11-15).
    eligible = sorted((r for r in results if r.get("eligible") is True), key=lambda r: -(r.get("max_ltv") or 0))
    ineligible = [r for r in results if r.get("eligible") is False]
    errors = [r for r in results if r.get("eligible") is None]
    if eligible:
        top = eligible[0]["max_ltv"]
        best = [r["program"] for r in eligible if r["max_ltv"] == top]
        parts.append(f"**Best fit: {top:g}% max LTV** on {_and(best)}. "
                     f"{len(eligible)} of {len(results)} program{'s' if len(results) != 1 else ''} take this deal.")
        rows = "\n".join(
            f"| {r['program']} | **{r['max_ltv']:g}%** | {' '.join(x for x in (r.get('cell', ''), r.get('cite')) if x)} | "
            f"{', '.join(r.get('overlays') or []).replace('|', '/') or 'none'}{' ⚠️ stacked' if r.get('stacked') else ''} |"
            for r in eligible)
        parts.append("**Eligible programs**\n\n| Program | Max LTV | Matrix cell | Overlays and notes |\n"
                     f"|---|---|---|---|\n{rows}")
    if ineligible:
        parts.append("**Not eligible**\n\n" + "\n".join(
            f"- {r['program']}: {r.get('error') or r.get('cell') or 'ineligible per matrix'}" for r in ineligible))
    if errors:
        parts.append("**Could not check**\n\n" + "\n".join(
            f"- {r['program']}: {r.get('error', 'unknown error')}" for r in errors))
    if any(r.get("stacked") for r in eligible):
        parts.append("⚠️ Stacked means more than one reduction was applied. Confirm with underwriting that they stack.")
    if any("Table only" in o for r in results for o in r.get("overlays") or []):   # Conventional, FHA, VA
        parts.append("*Pick a program to see its row on the sheet and the footnotes on that cell.*")
    else:
        parts.append("*Overlays checked against each program's guidelines. Pick a program to see the quotes, "
                     "the math, and anything left out.*")
    return "\n\n".join(parts)


RULES_STATUS = {
    "unapproved": "Overlay rules for this program aren't approved yet",
    "changed": "This program's overlay rules or PDF changed since you approved them",
    "bad_quotes": "Some overlay rule quotes aren't in the PDF word for word",
}


def rules_overlays(question: str, history: list[dict], res: dict, rules: dict):
    """Approved overlay rules, applied by Python to the facts the user stated. No model involved."""
    said = " ".join([*(m["content"] for m in history[-4:] if m["role"] == "user"), question])
    raw = said_scenario(question, history)
    facts = overlay_rules.extract_facts(said, raw.occupancy, raw.purpose, raw.fico, raw.loan_amount)
    out = overlay_rules.apply_rules(rules["rules"], facts, rules["source"])
    kept = [Adjustment(trigger="", **{k: a[k] for k in ("reason", "kind", "value", "file", "page", "quote")})
            for a in out["applied"]]
    calc = apply_adjustments(res["ltv"], [a.model_dump() for a in kept])
    notes = [f"⚠️ {c}" for c in out["confirm"]] + out["unknown"]
    return kept, [], notes, calc


def _lower_first(s: str) -> str:
    return s[:1].lower() + s[1:]


def checked_overlays(question: str, history: list[dict], crit, res: dict, docs_text: str, model: str,
                     rules: dict | None = None):
    """Approved rules if the program has them. Programs with no rules file: the AI finds overlays, Python gates
    each one (check_adjustment) and does the math. Returns (kept, rejected [(adj, why)], cited notes, calc).
    A program whose rules aren't approved never gets here: callers stop at the matrix cell."""
    if rules:
        if rules["status"] != "approved":
            raise ValueError(RULES_STATUS[rules["status"]])
        return rules_overlays(question, history, res, rules)
    return _ai_overlays(question, history, crit, res, docs_text, model)


def _ai_overlays(question: str, history: list[dict], crit, res: dict, docs_text: str, model: str):
    convo = "\n".join(f"{m['role']}: {m['content'][:500]}" for m in history[-4:])
    adj = ask_json(
        ADJ_SYSTEM,
        f"Scenario: {question}\nEarlier messages:\n{convo}\n\nBase from matrix: {res['cell']} "
        f"({'; '.join(res['trace'])})\n\nGUIDELINES:\n\n{docs_text}",
        Adjustments, model,
    )
    doc = _norm(docs_text)
    facts = " ".join([question, crit.column, *(d.value for d in crit.dims), *res["trace"],
                      *(m["content"] for m in history if m["role"] == "user")])
    kept, rejected = [], []
    for a in adj.adjustments:
        if not a.quote.strip() or not a.file.strip():
            continue   # no source at all: the AI talking itself out of an overlay showed up as "(, p. 0)"
        why = check_adjustment(a, doc, facts)
        (rejected.append((a, why)) if why else kept.append(a))
    calc = apply_adjustments(res["ltv"], [a.model_dump() for a in kept])
    notes = [n for n in adj.notes if re.search(r"p\.\s*\d", n)]   # uncited notes are the AI talking, not the doc
    return kept, rejected, notes, calc


def python_mapping(df, raw: RawScenario) -> tuple[str, dict] | None:
    """Fallback when the AI says occupancy/purpose are missing but the user gave them:
    pick the one column that fits and fill loan amount/FICO dims. None if it isn't clear cut."""
    cols = value_columns(df)
    stated = _occ_keys(raw.occupancy or "")
    if any(_occ_keys(c) for c in cols):
        cols = [c for c in cols if _occ_keys(c) & stated]
    rx = {"Purchase": r"purchase", "Rate/Term Refinance": r"rate", "Cash Out Refinance": r"cash"}.get(raw.purpose or "")
    cols = [c for c in cols if re.search(rx, c, re.I)] if rx else []
    if len(cols) != 1:
        return None
    dims = {}
    for d in dimension_columns(df):
        if "loan" in d.lower() and raw.loan_amount:
            dims[d] = str(raw.loan_amount)
        elif "fico" in d.lower() and raw.fico:
            dims[d] = str(raw.fico)
        else:
            return None
    return cols[0], dims


def scenario_answer(question: str, history: list[dict], mats: list[dict], docs_text: str, model: str,
                    rules: dict | None = None) -> str | None:
    """Returns markdown if this is a scenario question, None if it isn't."""
    if not mats:
        return None
    convo = "\n".join(f"{m['role']}: {m['content'][:500]}" for m in history[-4:])
    crit = ask_json(
        CRITERIA_SYSTEM,
        f"Matrices:\n{describe_matrices(mats)}\n\nEarlier messages:\n{convo}\n\nQuestion: {question}",
        Criteria, model,
    )
    if not crit.is_scenario:
        return None
    raw = said_scenario(question, history)
    if crit.missing:
        # The model sometimes says occupancy/purpose are missing when they're right there. Python decides.
        idx = crit.matrix if 0 <= crit.matrix < len(mats) else (0 if len(mats) == 1 else -1)
        mapped = python_mapping(mats[idx]["df"], raw) if idx >= 0 and not raw.missing else None
        if not mapped:
            return "To pull the exact number I need: **" + ", ".join(raw.missing or crit.missing) + "**."
        crit.matrix, crit.column, crit.missing = idx, mapped[0], []
        crit.dims = [DimValue(name=k, value=v) for k, v in mapped[1].items()]
    if not 0 <= crit.matrix < len(mats):
        return None

    m = mats[crit.matrix]
    if m["status"] != "verified":
        return (f"**{m['file']}** hasn't been verified yet, so I won't quote numbers from it. "
                "Open **Verify Documents** in the sidebar, check the matrix against the PDF, and approve it.")
    probs = header_problems(m["df"])
    if probs:
        return (f"The column headers on **{m['file']}** look wrong, so I won't quote numbers from it:\n"
                + "\n".join(f"- {p}" for p in probs)
                + "\n\nOpen **Verify Documents**, re-read the PDF, and approve it again.")
    ref = m.get("reference") or {}
    if ref.get("status") == "mismatch":
        return (f"**{m['file']}** doesn't match the Revo site's copy of this matrix ({ref['source']}), "
                "so I won't quote numbers from it:\n" + "\n".join(f"- {d}" for d in ref["diffs"][:5])
                + "\n\nCheck the PDF in **Verify Documents** and fix whichever side is wrong.")

    blocked = occupancy_block(raw.occupancy, mats, docs_text)
    if blocked:
        return f"**Not eligible.** {blocked}"

    # The numbers the user typed beat the AI's copy of them ("$1.2m" came back as "${400000}" style text)
    for d in crit.dims:
        if "loan" in d.name.lower() and raw.loan_amount:
            d.value = str(raw.loan_amount)
        elif "fico" in d.name.lower() and raw.fico:
            d.value = str(raw.fico)
    res = lookup(m["df"], {d.name: d.value for d in crit.dims}, crit.column)
    out = [f"*Matrix:* {matrix_cite(m, res)}"] + [f"- {t}" for t in res["trace"]]
    if ref.get("status") == "match":
        out.append("- ✅ Matrix matches the Revo site's copy cell for cell")
    if not res["ok"]:
        return "\n".join(out + ["", f"**Can't price this off the matrix:** {res['error']}"])
    if not res["eligible"]:
        return "\n".join(out + ["", f"**Not eligible.** The matrix shows **{res['cell']}** for this scenario."])
    if rules and rules["status"] != "approved":
        # This program's overlays are written down as rules. Until they're approved, nobody (AI included) decides
        # which apply, so there's no final number. The AI guessing here gave 80% and 70% on a 75% deal.
        return "\n".join(
            [f"**No final LTV yet:** {_lower_first(RULES_STATUS[rules['status']])}.", ""] + out
            + [f"- Matrix cell: **{res['cell']}** (before overlays, not the final max)", "",
               "Overlays like credit events, condo type, declining market and seasoning can lower this. "
               "Approve the overlay rules in **Verify Documents** and ask again for the final number."])

    kept, rejected, notes, calc = checked_overlays(question, history, crit, res, docs_text, model, rules)

    head = "**Not eligible**" if not calc["eligible"] else f"**Max LTV/CLTV: {calc['final']:g}%**"
    lines = [head, ""] + out + [f"- Matrix cell: **{res['cell']}**"]
    if rules and rules["status"] == "approved":
        lines += ["", "*Overlays from your approved rules for this program, applied by Python. "
                      "Assumes none of the \"If\" items under Also check apply.*"]
    if kept:
        lines += ["", "**Overlays applied**"]
        for a in kept:
            lines.append(f"- {a.kind.title()}{'' if a.kind == 'ineligible' else f' {a.value:g}%'}: {a.reason} "
                         f"({a.file}, p. {a.page}) ✅\n  > {a.quote}")
    if rejected:
        lines += ["", "**Not applied, check if they fit this deal**"]
        for a, why in rejected:
            lines.append(f"- ⚠️ {a.reason} ({a.file}, p. {a.page}): left out because {why}\n  > {a.quote}")
    if calc.get("steps"):
        lines += ["", "**Math**"] + [f"- {s}" for s in calc["steps"]]
    warnings = list(res["notes"])
    if calc.get("stacked"):
        warnings.append("More than one reduction was stacked. Confirm with underwriting that they stack.")
    if warnings:
        lines += [""] + [f"⚠️ {w}" for w in warnings]
    if notes:
        lines += ["", "**Also check**"] + [f"- {n}" for n in notes]
    return "\n".join(lines)
