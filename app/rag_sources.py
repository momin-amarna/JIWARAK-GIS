"""Reviewed summaries and physical source pages for the local document index."""

from app.core import CORPUS


PLANNING_PDF = ("https://documents1.worldbank.org/curated/en/257131468140639464/"
                "pdf/Area-C-and-the-future-of-the-Palestinian-economy.pdf")
REGISTRATION_PDF = ("https://documents1.worldbank.org/curated/en/099052225065079533/"
                    "pdf/P507514-f8ca1b82-6b46-468c-921e-5a9b13c7b3c7.pdf")
PLANNING_ID = "wb-89370-43"
REGISTRATION_ID = "mof-p507514-4"

ADDITIONS = (
    {
        "id": PLANNING_ID, "dataset": CORPUS, "page": 43,
        "title": "Area C and the Future of the Palestinian Economy",
        "publisher": "World Bank · Orhan Niksic, Nur Nasser Eddin, Massimiliano Cali",
        "version": "World Bank Studies, 2014 · DOI 10.1596/978-1-4648-0193-8",
        "licence": "CC BY 3.0 IGO · https://creativecommons.org/licenses/by/3.0/igo/",
        "url": f"{PLANNING_PDF}#page=43", "heading": "خطط التوسع العمراني في المنطقة ج",
        "excerpt": "وصفت دراسة البنك الدولي لعام 2014 مخططات جزئية حدّدت نطاق التوسع لبعض تجمعات المنطقة ج، "
                   "وأشارت إلى أن غالبية القرى التي تناولتها لم تكن لديها خطط من هذا النوع. هذه خلاصة عربية للدراسة "
                   "التاريخية، أعدها عقارك ويتحمل مسؤوليتها، ولم يعتمدها البنك الدولي.",
        "topics": ["مخططات التوسع", "التوسع العمراني", "توسع عمراني", "التخطيط العمراني", "التخطيط الحضري",
                   "مخططات جزئية", "مخططات هيكلية", "مخطط جزئي"],
        "excerpt_type": "تلخيص عربي لصفحة المصدر",
    },
    {
        "id": REGISTRATION_ID, "dataset": CORPUS, "page": 4,
        "title": "Second Real Estate Registration Project (RERP II) — Stakeholder Engagement Plan",
        "publisher": "وزارة المالية الفلسطينية · منشور في مستودع وثائق البنك الدولي",
        "version": "P507514 · نسخة التفاوض، 21 مايو 2025",
        "licence": "استشهاد أكاديمي وخلاصة واقعية · https://www.worldbank.org/ext/en/legal/terms-conditions/reproduction-and-use",
        "url": f"{REGISTRATION_PDF}#page=4", "heading": "هدف مشروع التسجيل العقاري الثاني",
        "excerpt": "تصف نسخة التفاوض لمشروع التسجيل العقاري الثاني مواصلة التسجيل المنهجي للعقارات في منطقتي أ وب "
                   "في الضفة الغربية وتحسين خدمات التسجيل والمعاملات العقارية. الصفحة توثق هدف المشروع وقت نشرها.",
        "topics": ["التسجيل العقاري الثاني", "مشروع التسجيل العقاري", "التسجيل المنهجي للعقارات",
                   "التسجيل المنهجي للاراضي", "المشروع العقاري الثاني", "rerp ii", "p507514"],
        "excerpt_type": "تلخيص عربي لصفحة المصدر",
    },
)
