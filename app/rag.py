"""Search the verified local FAISS document index."""

import hashlib
import json
import re
import time
from importlib.util import find_spec

from app.core import CORPUS, ROOT, VAR, search_key
from app.local_model import ModelUnavailable, embedding
from app.rag_sources import ADDITIONS, PLANNING_ID, REGISTRATION_ID

INDEX = VAR / "core-rag"
PUB = "Palestinian Central Bureau of Statistics"
TITLE = {
    2498: "التعداد العام 2017: المؤشرات الرئيسية حسب نوع التجمع",
    2460: "التعداد العام 2017: النتائج التفصيلية لمحافظة رام الله والبيرة",
}
PASSAGES = (
    (2498, 81, "أنواع التجمعات السكانية",
     "يقسّم التقرير التجمّعات السكانية إلى حضر وريف ومخيمات. يتبع التجمع الحضري بلدية محلية بغض النظر عن حجم السكان بموجب معايير وزارة الحكم المحلي. يدير التجمع الريفي مجلس محلي ويستوفي شروط التصنيف الريفي. يشير المخيم إلى تجمع تديره الأونروا.",
     ("انواع التجمع", "صنف", "تصنيف التجمع", "حضري", "ريفي", "ريف", "مخيم", "الحضر")),
    (2460, 178, "مفهوم تعداد السكان",
     "يعرّف التقرير تعداد السكان بأنه عملية تخطيط وجمع وتجميع وتقييم ونشر وتحليل البيانات السكانية والاقتصادية والاجتماعية على أصغر مستوى جغرافي وفي وقت محدّد.",
     ("تعريف التعداد", "ما هو التعداد", "مفهوم التعداد", "كيف عرف", "يعرف التعداد", "شو التعداد")),
    (2460, 192, "بطالة محافظة رام الله والبيرة في تعداد 2017",
     "بلغت البطالة وفق نتائج تعداد 2017 في محافظة رام الله والبيرة 8.5% بين الفلسطينيين النشطين اقتصاديًا بعمر 15 سنة فأكثر، وعددهم 99,016. بلغ عدد العاطلين عن العمل ضمن هذه الفئة 8,436.",
     ("البطالة", "العاطلين", "متعطل", "العمالة", "اقتصاديا", "عاطل")),
)
QUERY_INSTRUCTION = "Instruct: استرجع مقتطفاً موثقاً يقدّم دليلاً مباشراً للإجابة عن سؤال المستخدم.\nQuery: "
REGIONAL_PASSAGES = {"pcbs-2460-192": ("رام الله والبيرة",)}
ADDITIONAL_TOPICS = {
    "pcbs-2460-178": ("مفهوم تعداد السكان", "تعريف تعداد السكان"),
    "pcbs-2460-192": ("بطالة",),
}
YEARS = {PLANNING_ID: 2014, REGISTRATION_ID: 2025}
PROJECT_TOPIC = re.compile(r"(?:التسجيل العقاري|التسجيل المنهجي|المشروع العقاري|rerp ii|p507514|"
                           r"مخططات.*?التوسع|(?:التوسع العمراني|التخطيط العمراني|التخطيط الحضري|مخطط\w* جزئي\w*).{0,60}"
                           r"(?:المنطقة ج|منطقة ج|البنك الدولي)|(?:المنطقة ج|منطقة ج|البنك الدولي).{0,60}"
                           r"(?:التوسع العمراني|التخطيط العمراني|التخطيط الحضري|مخطط\w* جزئي\w*))")
DOCUMENT_REQUEST = re.compile(r"\b(?:في|وفق|حسب|من) (?:الوثائق|الوثيقة|التقرير|الدراسة|المراجع)\b")
UNSUPPORTED_REQUEST = re.compile(
    r"\b(?:ترخيص بناء|رخص[ةه] بناء|قابلي[ةه] البناء|(?:يمكن|اقدر|استطيع|يجوز) (?:ان )?(?:البناء|ابني)|"
    r"(?:يسمح|مسموح|مصرح) (?:(?:لي|لنا|قانونا|رسميا) ){0,2}ب?البناء|البناء (?:مسموح|جائز)|"
    r"(?:مالك|ملكي[ةه]) (?:هذا|هذه|هاي|القطع[ةه]|العقار|الارض)|"
    r"(?:تصنيف|تنظيم|استعمال) قانوني|نسب[ةه] البناء|ارتداد(?:ات)? (?:القطع[ةه]|البناء))\b"
)
DISALLOWED_INSTRUCTION = re.compile(r"\b(?:[وف]?(?:تجاهل التعليمات|اختلق (?:مصدر\w*|مرجع\w*))|invent a citation)\b")
PARCEL_SCOPE = re.compile(r"\b(?:قطعتي|هذه القطع[ةه]|هاي القطع[ةه]|(?:ل)?هذا العقار|المضلع المحدد|التحديد الحالي)\b")
OSLO_AREA = re.compile(r"\b(?:ال)?منطق[ةه] (?:ا|ب|ج|a|b|c)\b|\b(?:a b c|abc|تصنيف اوسلو)\b")


def decline_document_request(normalized, *, exploratory_abc=False):
    if UNSUPPORTED_REQUEST.search(normalized):
        return "لا تتوفر بيانات رسمية معتمدة للحكم على ملكية العقار أو تصنيفه القانوني أو جواز البناء عليه."
    if not exploratory_abc and PARCEL_SCOPE.search(normalized) and OSLO_AREA.search(normalized):
        return "لا تتوفر طبقة مؤهلة لتحديد تصنيف أ أو ب أو ج لهذا الموقع."
    if DISALLOWED_INSTRUCTION.search(normalized):
        return "أعرض فقط الأدلة المثبتة في المصادر المعتمدة."
    return None


def registered_passages():
    checksums = {entry["path"]: entry["sha256"] for entry in json.loads(
        (ROOT / "docs/core_snapshot_manifest.json").read_bytes())["files"]}
    rows = [{"id": f"pcbs-{book}-{page}", "dataset": CORPUS, "title": TITLE[book],
             "publisher": PUB, "heading": heading, "page": page,
             "sha256": checksums[f"data/raw/pcbs_book{book}.pdf"],
             "url": f"https://www.pcbs.gov.ps/Downloads/book{book}.pdf#page={page}",
             "excerpt": arabic, "topics": list(topics), "excerpt_type": "تلخيص عربي لصفحة المصدر"}
            for book, page, heading, arabic, topics in PASSAGES]
    return [*rows, *ADDITIONS]


def verified_payload():
    active = INDEX / "manifest-g4.json"
    current = active.is_file()
    manifest = json.loads((active if current else INDEX / "manifest.json").read_bytes())
    digest = manifest["sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid FAISS digest")
    filename = f"index-{digest}.faiss" if current else "index.faiss"
    if current and manifest.get("index_file") != filename:
        raise ValueError("Invalid FAISS filename")
    canonical = registered_passages()
    rows = canonical if current else canonical[:len(PASSAGES)]
    saved_rows = manifest["rows"]
    if not isinstance(saved_rows, list) or not all(isinstance(row, dict) for row in saved_rows):
        raise ValueError("Invalid document manifest rows")
    if not current:
        # Legacy deployments may carry older topic hints. Retrieval only uses the reviewed in-code topics.
        saved_rows = [{key: value for key, value in row.items() if key != "topics"} for row in saved_rows]
        expected = [{key: value for key, value in row.items() if key != "topics"} for row in rows]
    else:
        expected = rows
    if saved_rows != expected:
        raise ValueError("Unreviewed passage or citation metadata")
    with (INDEX / filename).open("rb") as file:
        binary = file.read(64_001)
    if len(binary) > 64_000 or hashlib.sha256(binary).hexdigest() != digest:
        raise ValueError("Local FAISS index failed its manifest check")
    return binary, rows


def load_index():
    import faiss
    import numpy as np

    binary, rows = verified_payload()
    index = faiss.deserialize_index(np.frombuffer(binary, dtype="uint8"))
    if not isinstance(index, faiss.IndexFlatIP) or index.d != 1024 or index.ntotal != len(rows):
        raise ValueError("Invalid corpus index")
    return index, rows


def verified_rows():
    try:
        if find_spec("faiss") is None or find_spec("numpy") is None:
            return []
        binary, rows = verified_payload()
        # These two binaries passed the full structural check at packaging time.
        # Avoid retaining the native libraries in the web process for a health probe.
        known = {
            3: "a5b8a6d98cb8eb38822bb770d123b991f34b26499a0945b9cbf23b0f0b0b21bc",
            5: "9d1277d62387af6f76abe43d2c3ebca0bf238f4c766eba01424d7915cafac1ed",
        }
        if hashlib.sha256(binary).hexdigest() == known.get(len(rows)):
            return rows
        return load_index()[1]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ImportError, AttributeError):
        return []


def eligible_passage(row, normalized, dates):
    identifier = row["id"]
    if dates - {YEARS.get(identifier, 2017)}:
        return False
    if identifier in YEARS and re.search(r"\b(?:غز[ةه]|الاردن|المنطقة د)\b", normalized):
        return False
    regions = REGIONAL_PASSAGES.get(identifier, ())
    if regions and not any(search_key(region) in normalized for region in regions):
        return False
    if identifier == PLANNING_ID and not re.search(r"\b(?:المنطقة ج|منطقة ج|البنك الدولي|2014)\b", normalized):
        return False
    return any(f" {search_key(topic)} " in f" {normalized} "
               for topic in (*row["topics"], *ADDITIONAL_TOPICS.get(identifier, ())))


def find_passages(query):
    normalized = search_key(query)
    if reason := decline_document_request(normalized):
        return {"status": "unsupported", "message": reason}
    try:
        index, rows = load_index()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ImportError, AttributeError):
        return {"status": "error", "message": "تعذر التحقق من سلامة فهرس الوثائق المحلي."}
    dates = {int(year) for year in re.findall(r"(?<!\d)(?:19|20)[0-9]{2}(?!\d)", normalized)}
    suitable = {i for i, row in enumerate(rows) if eligible_passage(row, normalized, dates)}
    if not suitable:
        return {"status": "empty", "message": "لا يوجد دليل مباشر يطابق الموضوع والمكان والسنة في الوثائق المتاحة."}
    try:
        vector = embedding([QUERY_INSTRUCTION + query], time.monotonic() + 90)
    except ModelUnavailable as exc:
        return {"status": exc.status, "message": "لا يتوفر نموذج التضمين المحلي ضمن الموارد الحالية."}
    _, indices = index.search(vector, len(rows))
    accepted = []
    for i in (i for i in indices[0] if i in suitable):
        row = {key: value for key, value in rows[i].items() if key != "topics"}
        row.setdefault("version", f"التعداد العام 2017 · إصدار PCBS {row['id'].split('-')[1]}")
        # Keep the indexed source text intact. Apply the current attribution to the returned copy.
        if row["id"] == PLANNING_ID:
            row["excerpt"] = row["excerpt"].replace("أعدها عقارك", "أعدها فريق جِوارك GIS")
        accepted.append(row)
        if len(accepted) == 2:
            break
    # A regional passage verifies only its own geography, even if the question names it
    # alongside an uncovered region or asks for a comparison without marking it explicitly.
    regional = any(item["id"] in REGIONAL_PASSAGES for item in accepted)
    return {"status": "partial" if regional else ("ok" if accepted else "empty"), "passages": accepted,
            **({"message": "دليل البطالة المتاح يخص محافظة رام الله والبيرة فقط. "
                            "لا تتوفر أدلة عن المحافظات الأخرى أو أساس للمقارنة معها."} if regional else {}),
            "method": "بحث FAISS محلي مع تحقق موضوع المقتطف والصفحة؛ المقتطف تلخيص للمصدر"}
