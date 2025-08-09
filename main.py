# -*- coding: utf-8 -*-
"""
행정사 사무소 안내 챗봇 – Kakao i OpenBuilder Skill 서버 (FastAPI)
v2.1 (상세페이지 강화: 필요서류/절차/주의/기간·비용 섹션)

- 최초 진입: 인삿말
- 인기/전체 업무: basicCard 캐러셀(버튼 탭 → 항목명 발화)
- 상세: 항목 클릭 시 '개요/예시/필요서류/절차/주의/기간·비용' 섹션 순차 출력
- 연락 남기기: 이름 → 연락처 → 업무 → 내용
"""

import os
import re
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

SERVICE_NAME = os.getenv("SERVICE_NAME", "행정사 사무소")
KST = timezone(timedelta(hours=9))

app = FastAPI(title=f"{SERVICE_NAME} Kakao Skill Server")

# ==============================
# 메모리 스토어 (데모용)
# ==============================
sessions: Dict[str, Dict[str, Any]] = {}
submissions: List[Dict[str, Any]] = []  # 운영에선 DB/시트 권장

# ==============================
# Kakao 응답 유틸
# ==============================
def q(label: str, message_text: Optional[str] = None):
    return {"label": label, "action": "message", "messageText": message_text or label}

def simple_text(text: str):
    return {"simpleText": {"text": text}}

def basic_card(title: str, desc: str, buttons: Optional[List[Dict[str, Any]]] = None):
    card = {"basicCard": {"title": title[:50] if title else "", "description": desc[:1000] if desc else ""}}
    if buttons:
        card["basicCard"]["buttons"] = buttons
    return card

def basic_carousel(items: List[Tuple[str, str]]):
    cards = []
    for title, desc in items:
        cards.append({
            "title": title[:50],
            "description": desc[:1000],
            "buttons": [
                {"label": "자세히 보기", "action": "message", "messageText": title}
            ]
        })
    return {"carousel": {"type": "basicCard", "items": cards}}

def make_response(outputs: List[Dict[str, Any]], quick_replies: Optional[List[Dict[str, Any]]] = None):
    return {"version": "2.0", "template": {"outputs": outputs, "quickReplies": quick_replies or []}}

def chunk(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i+n]

# ==============================
# 서비스 카탈로그 (상세필드 추가)
# fields:
# - desc(개요), examples(예시 리스트), need(필요서류 리스트),
# - process(절차 단계 리스트), notes(주의/팁 리스트), timing(기간 안내), fee(비용/수수료 안내)
# ==============================
POPULAR = ["출입국·비자", "일반음식점 영업신고", "행정심판/이의신청/진정", "내용증명·사실확인서", "정보공개청구"]

SERVICE_CATALOG: Dict[str, Dict[str, Any]] = {
    "출입국·비자": {
        "desc": "체류연장, 자격변경, 초청장, 사증발급인정서 등 출입국 민원의 절차·서류 안내.",
        "examples": ["E-7 체류기간 연장", "F-2/F-5 자격변경", "C-3 초청장/사증발급인정서", "외국인등록, 체류지 변경"],
        "need": ["여권/ARC 사본", "재직·소득 증빙", "주소지 증빙", "초청/고용 관련 서류"],
        "process": ["사안 파악 → 필요서류 체크", "온라인/방문 접수", "추가보완 대응", "허가 결과 수령"],
        "notes": ["체류기한 만료 전 최소 2~4주 여유 권장", "자격별 심사 포인트 상이"],
        "timing": "보통 2~6주 (자격/지역/보완 여부에 따라 상이)",
        "fee": "대행비 별도, 관납료는 자격별로 상이",
    },
    "일반음식점 영업신고": {
        "desc": "시설기준 점검·위생교육 확인·기초서류 사전정리 및 현장 보완 포인트 안내.",
        "examples": ["시설기준 체크리스트", "위생교육 이수 경로", "간판·배수·환기 보완"],
        "need": ["신분증", "임대차계약서/소유증빙", "건축물대장", "구청·소방 확인서류(필요시)"],
        "process": ["시설기준 확인", "위생교육 이수", "서류 준비", "관할 구청 신고", "현장 확인(필요시)"],
        "notes": ["시설기준 미달 시 보완 필요", "간판/배수/악취 민원 대비"],
        "timing": "1~2주(보완 시 추가 소요)",
        "fee": "수수료 소액 + 대행비 별도",
    },
    "행정심판/이의신청/진정": {
        "desc": "처분취소·무효확인, 이의신청, 진정 등 전략 설계 및 입증 구조화.",
        "examples": ["학교폭력 불복", "영업정지·과태료 이의", "부작위 위법확인"],
        "need": ["처분서/통지서", "사실관계 타임라인", "증빙(사진/영상/녹취/공문)", "관련 법령·내부지침"],
        "process": ["처분 검토·기한 확인", "쟁점·입증계획 수립", "심판청구서/이의신청서 작성", "증거정리·보완", "제출·진행 모니터링"],
        "notes": ["제소기간 엄수(보통 통지일로부터 90일·안전하게는 60일 이내)", "증거의 신뢰성과 정합성 중요"],
        "timing": "1~3개월(사안·기관 혼잡도에 따라 상이)",
        "fee": "인지/송달료 소액, 대행·작성비 별도",
    },
    "내용증명·사실확인서": {
        "desc": "분쟁 예방/대응을 위한 통지 문서 및 사실구조화 지원.",
        "examples": ["채권·임대차 통지", "하자보수 요청", "사실확인서·진술서"],
        "need": ["당사자 인적사항", "사실관계 타임라인", "증빙(계약·송금·대화기록)", "요청사항 요지"],
        "process": ["사실관계 정리", "법적 리스크 점검", "문안 작성", "발송·도달 확인", "후속 조치(협상·소송·행정절차)"],
        "notes": ["허위 기재 금지", "도달·수신증빙 확보 중요"],
        "timing": "당일~3일",
        "fee": "우체국 접수비 + 작성비 별도",
    },
    "정보공개청구": {
        "desc": "공개청구/이의신청 구조, 범위 설계, 비공개사유 대응 포인트.",
        "examples": ["감사결과/처분서", "용역계약·입찰자료", "회의록·결재문서"],
        "need": ["목적·활용계획", "소관기관 특정", "기간·키워드", "비공개 예상사유 검토"],
        "process": ["대상 문서 특정", "청구서 작성·제출", "보완·제3자 통지 대응", "부분공개/비공개 시 이의신청"],
        "notes": ["개인정보·영업비밀 비공개 범위 유의", "기관별 양식/포털 다름"],
        "timing": "10일 내 처리(연장 가능)",
        "fee": "열람·사본 비용 발생 가능, 작성·대행비 별도",
    },
    "법인/사업자": {
        "desc": "법인설립·정관·등기 이후 인허가 연계 안내",
        "examples": ["정관 작성", "사업자등록", "업종별 인허가 연계"],
        "need": ["대표자 신분증", "정관(안)", "임대차/주소지 증빙"],
        "process": ["설립 구조 설계", "정관 작성", "등기·사업자등록", "인허가 연계"],
        "notes": ["목적사업·업종 코드 정확히"],
        "timing": "1~2주",
        "fee": "수수료 + 대행비",
    },
    # 이하 항목들도 필요 시 동일 패턴으로 확장 가능
    "공장설립/개발행위": {"desc": "입지검토, 인허가 협의, 개발행위·공장등록"},
    "건설업/폐기물/에너지": {"desc": "면허·변경·양도양수, 폐기물처리업, 태양광 인허가"},
    "운전면허/벌점": {"desc": "행정처분 이의, 교육·특례 검토"},
    "학교폭력": {"desc": "분쟁조정·행정심판·서면 대응 구조화"},
    "외국인등록/체류": {"desc": "외국인등록, 체류지 변경, 가족초청"},
    "민원/진정": {"desc": "공사소음, 환경, 도로·안전 민원 서면 구성"},
}
ALL_SERVICE_NAMES = list(SERVICE_CATALOG.keys())

# ==============================
# 세션/인삿말
# ==============================
def ensure_session(user_key: str) -> Dict[str, Any]:
    if user_key not in sessions:
        sessions[user_key] = {"greeted": False, "stage": None, "contact": {}}
    return sessions[user_key]

def greeting_text() -> str:
    return (
        f"안녕하세요, {SERVICE_NAME}입니다.\n"
        "필요한 업무를 고르면 절차·서류·다음 행동을 간단히 안내합니다.\n\n"
        "• 인기 업무 살펴보기\n"
        "• 전체 업무 목록 보기\n"
        "• 연락 남기기 (이름·연락처·업무·내용)\n"
        "• 기타 업무 남기기 (자유기술)\n\n"
        "원하시는 메뉴를 선택해 주세요."
    )

# ==============================
# 라우트: 헬스체크
# ==============================
@app.get("/")
async def root():
    return {"ok": True, "service": SERVICE_NAME, "time": datetime.now(KST).isoformat()}

@app.get("/health")
async def health():
    return {"status": "UP"}

# ==============================
# 코어: 메시지 처리
# ==============================
MAIN_QUICK = [
    q("인기 업무"), q("전체 업무"), q("연락 남기기"), q("기타 업무 남기기"), q("도움말")
]

PHONE_RE = re.compile(r"[0-9+][0-9\- ]{7,}")

def reset_contact_flow(state: Dict[str, Any]):
    state["stage"] = None
    state["contact"] = {}

def start_contact_flow() -> List[Dict[str, Any]]:
    return [simple_text("연락 남기기 절차를 시작합니다.\n이름을 입력해 주세요.")]

def handle_contact_stage(user_key: str, utterance: str) -> Tuple[List[Dict[str, Any]], bool]:
    state = ensure_session(user_key)
    contact = state["contact"]

    if state["stage"] is None:
        state["stage"] = "contact:name"
        return start_contact_flow(), False

    if state["stage"] == "contact:name":
        contact["name"] = utterance.strip()
        state["stage"] = "contact:phone"
        return [simple_text("연락처(전화번호)를 입력해 주세요.")], False

    if state["stage"] == "contact:phone":
        phone = " ".join(PHONE_RE.findall(utterance)) or utterance.strip()
        contact["phone"] = phone
        state["stage"] = "contact:category"
        examples = [(n, SERVICE_CATALOG[n]["desc"]) for n in POPULAR]
        return [
            simple_text("어떤 업무에 관한 문의인지 선택하거나 직접 입력해 주세요."),
            basic_carousel(examples)
        ], False

    if state["stage"] == "contact:category":
        contact["category"] = utterance.strip()
        state["stage"] = "contact:details"
        return [simple_text("간단한 내용(사실관계·희망사항)을 적어 주세요.")], False

    if state["stage"] == "contact:details":
        contact["details"] = utterance.strip()
        submission = {
            "ts": datetime.now(KST).isoformat(),
            "user_key": user_key,
            **contact,
        }
        submissions.append(submission)
        reset_contact_flow(state)
        return [simple_text("접수가 완료되었습니다. 상담사가 확인 후 연락드리겠습니다.\n대화 중 언제든지 '연락 남기기'로 추가 접수가 가능합니다.")], True

    reset_contact_flow(state)
    return [simple_text("연락 남기기 흐름이 초기화되었습니다. '연락 남기기'로 다시 시작해 주세요.")], True

def render_service_detail(name: str) -> List[Dict[str, Any]]:
    """상세 섹션을 순차 출력"""
    svc = SERVICE_CATALOG[name]
    outputs: List[Dict[str, Any]] = []

    # 1) 개요 카드
    body = svc.get("desc", "")
    if svc.get("examples"):
        body += "\n\n[예시]\n- " + "\n- ".join(svc["examples"])
    outputs.append(
        basic_card(
            title=name,
            desc=body,
            buttons=[{"label": "연락 남기기", "action": "message", "messageText": "연락 남기기"}]
        )
    )

    # 2) 필요서류
    if svc.get("need"):
        need_text = "[필요서류]\n- " + "\n- ".join(svc["need"])
        outputs.append(simple_text(need_text))

    # 3) 절차
    if svc.get("process"):
        proc_text = "[절차]\n- " + "\n- ".join(svc["process"])
        outputs.append(simple_text(proc_text))

    # 4) 주의사항/팁
    if svc.get("notes"):
        notes_text = "[주의사항]\n- " + "\n- ".join(svc["notes"])
        outputs.append(simple_text(notes_text))

    # 5) 기간·비용
    timing = svc.get("timing")
    fee = svc.get("fee")
    if timing or fee:
        lines = []
        if timing: lines.append(f"소요기간: {timing}")
        if fee:    lines.append(f"비용/수수료: {fee}")
        outputs.append(simple_text("[기간·비용]\n" + "\n".join(lines)))

    # 6) 마무리 CTA
    outputs.append(simple_text("필요하시면 '연락 남기기'로 이름·연락처·간단한 사안을 남겨 주세요."))
    return outputs

def handle_intent(user_key: str, utterance: str) -> Dict[str, Any]:
    u = (utterance or "").strip()
    state = ensure_session(user_key)

    # 진행 중인 접수 흐름 우선
    if state["stage"] and state["stage"].startswith("contact:"):
        outputs, _ = handle_contact_stage(user_key, u)
        return make_response(outputs, MAIN_QUICK)

    # 홈/도움말
    if u in ("시작", "메뉴", "처음", "홈"):
        return make_response([simple_text("원하시는 항목을 선택해 주세요.")], MAIN_QUICK)

    if u in ("도움말", "help", "사용법"):
        return make_response([
            simple_text(
                "이용 방법:\n"
                "• '인기 업무' 또는 '전체 업무'에서 항목을 탭하세요(자세히 보기 버튼).\n"
                "• 항목 상세에서 [필요서류/절차/주의/기간·비용]을 확인할 수 있습니다.\n"
                "• '연락 남기기'로 이름·연락처·업무·내용을 남기면 상담사가 연락드립니다."
            )
        ], MAIN_QUICK)

    # 연락 남기기
    if u in ("연락 남기기", "상담 연결", "상담 신청"):
        ensure_session(user_key)["stage"] = None
        outputs, _ = handle_contact_stage(user_key, u)
        return make_response(outputs, [q("취소"), *MAIN_QUICK])

    if u in ("취소", "그만"):
        reset_contact_flow(ensure_session(user_key))
        return make_response([simple_text("진행을 취소했습니다.")], MAIN_QUICK)

    # 인기/전체 – 캐러셀
    if u in ("인기 업무", "인기"):
        items = [(name, SERVICE_CATALOG[name]["desc"]) for name in POPULAR]
        outputs = [basic_carousel(items), simple_text("궁금한 항목을 탭하면 상세 안내로 이동합니다.")]
        return make_response(outputs, MAIN_QUICK)

    if u in ("전체 업무", "전체", "목록"):
        names = ALL_SERVICE_NAMES
        outputs = [simple_text("전체 업무 목록입니다. 원하는 항목을 탭하세요.")]
        for group in chunk(names, 10):
            items = [(name, SERVICE_CATALOG[name].get("desc","")) for name in group]
            outputs.append(basic_carousel(items))
        return make_response(outputs, MAIN_QUICK)

    # 상세: 항목명이 그대로 들어오면 매칭 → 섹션 출력
    if u in SERVICE_CATALOG:
        return make_response(render_service_detail(u), [q("연락 남기기"), *MAIN_QUICK])

    # 키워드 힌트(간단 매핑)
    if any(k in u for k in ["비자", "체류", "출입국", "외국인"]):   return handle_intent(user_key, "출입국·비자")
    if any(k in u for k in ["음식", "보건소", "영업신고"]):         return handle_intent(user_key, "일반음식점 영업신고")
    if any(k in u for k in ["심판", "이의", "진정", "불복"]):       return handle_intent(user_key, "행정심판/이의신청/진정")
    if any(k in u for k in ["내용증명", "사실확인", "진술"]):       return handle_intent(user_key, "내용증명·사실확인서")
    if any(k in u for k in ["정보공개", "청구", "비공개"]):         return handle_intent(user_key, "정보공개청구")

    # 기타업무 유도
    return make_response(
        [simple_text("요청하신 사안을 표준 분류로 찾지 못했습니다.\n'기타 업무 남기기'로 내용을 남겨 주시면 확인 후 연락드리겠습니다.")],
        [q("기타 업무 남기기"), *MAIN_QUICK]
    )

# --------- 인입 라우트 ---------
@app.post("/message")
async def kakao_message(req: Request):
    try:
        data = await req.json()
        user_key = data.get("userRequest", {}).get("user", {}).get("id") or \
                   data.get("userRequest", {}).get("user", {}).get("properties", {}).get("botUserKey") or \
                   "anonymous"
        utterance = (data.get("userRequest", {}).get("utterance") or "").strip()

        state = ensure_session(user_key)
        outputs: List[Dict[str, Any]] = []

        # 1) 인삿말 – 세션당 최초 1회
        if not state.get("greeted"):
            outputs.append(simple_text(greeting_text()))
            state["greeted"] = True

        # 2) 본문 라우팅
        intent_resp = handle_intent(user_key, utterance if utterance else "메뉴")

        # 3) 결합
        combined_outputs = outputs + intent_resp["template"]["outputs"]
        quick_replies = intent_resp["template"].get("quickReplies", MAIN_QUICK)
        resp = make_response(combined_outputs, quick_replies)
        return JSONResponse(resp)

    except Exception as e:
        return JSONResponse(make_response([simple_text(f"오류가 발생했습니다: {str(e)}")], MAIN_QUICK))

# 운영자 점검용
@app.get("/admin/submissions")
async def admin_submissions():
    return {"count": len(submissions), "items": submissions[-50:]}
