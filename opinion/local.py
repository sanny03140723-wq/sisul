"""Offline, facility-specific rules over the exact title and snippet stored in the archive."""
from __future__ import annotations

from functools import lru_cache
import re

from .facilities import list_facilities


# Keep the question mark until the sentence's coordinated clauses have been classified.
_SENTENCE_END = re.compile(r"(?:(?<!\d)\.|\.(?!\d)|[!?。！？…\n])+")
_BREAK = re.compile(
    r"[;,]+|(?<=지만)\s*|(?<=[는은한인]데)\s+|"
    r"(?<=했고)\s+|(?<=하고)\s+|(?<=았고)\s+|(?<=었고)\s+|(?<=좋고)\s+|(?<=밝고)\s+|"
    r"(?<=않고)\s+|(?<=으며)\s+|(?<=으나)\s+|\s+(?:반면에?|하지만|반대로)\s+"
)
_ASKING = re.compile(
    r"(?:나요|까요|인가요|한가요|은가요|는가요|을까|을지요|는지요|습니까|일까|는지|을지|어때요|어떨지|어떤지)[\s~ㅋㅎ”’'\"\)]*$|"
    r"궁금(?:합|하|해|했|했습)|궁금(?:한데|한|합니까)|"
    r"(?:[는은을한운린]지|할지|될지)\s*.{0,15}(?:알고\s*싶|알려|문의|질문|여쭤|여쭙)|"
    r"(?:냐고|는지|을지)\s*(?:물었|물어|묻|문의했)|"
    r"(?:추천|조언|의견|후기|답변)(?:을|를|이|해)?\s*(?:좀\s*)?(?:부탁|주세|주실|주세요)|"
    r"(?:문의|질문)(?:드립|드려|합니다|입니다)|알려\s*(?:주세요|주세|주실)|"
    r"(?:[았었렸됐]으면\s*(?:합니다|해요|싶)|면\s*좋겠)"
)
# Earlier clauses in a question can describe a concrete experience ("늦었는데 ...인가요?").
_OBSERVED = re.compile(r"(?:[았었였했됐셨]|더라)(?:는?데|지만|고|어요|습니다|다)$|(?:습니다|더라고요|하다)$")
_ASSERTED = re.compile(r"(?:다|요|더군|더라|했음|였음|좋음|불편함|했지만|했는데|았는데|었는데)$")
_CAREER = re.compile(
    r"근무|근로\s*(?:조건|환경|시간)|직무|취업|취직|구직|입사|이직|퇴사|워라밸|"
    r"연봉|월급|급여|시급|야근|복리\s*후생|교대제|스케줄제|면접|자기\s*소개서|"
    r"업무\s*(?:강도|환경|하실|하시는|할\s*때)|(?:운전원|기사)로\s*(?:일|지원|도전)|"
    r"일해\s*(?:본|보신|보려)|일하(?:셨던|시는\s*분|실\s*때)|"
    r"(?:운전직|관리직|운전원|기사)\s*(?:으로\s*)?(?:지원|준비|도전)"
)
# A change back to the service user can occur even without repeating the facility name.
_SERVICE_SUBJECT = re.compile(
    r"이용자|이용객|이용해\s*(?:보|본)|이용하(?:기|면서)|승객(?:들)?(?:이|은|의|에게|으로|\s*입장)|승하차|"
    r"휠체어|탑승|탔[는더다]|탈\s*때|타실\s*때|기사님(?:의|이|은|\s*응대)|"
    r"배차(?:가|는|를|까지|\s*(?:대기|시간|지연))|대기\s*시간|예약(?:이|은|하기)|"
    r"산책로|관람석|객석|이용\s*(?:환경|후기|경험)"
)
_CAREER_INTERACTION = re.compile(r"(?:불친절|친절)(?:하|해|했|한)|응대(?:해|하|했)|도와\s*주(?:셨|신)")
_STAFF_NOTICE = re.compile(r"채용\s*(?:공고|일정)|(?:모집|채용).{0,12}(?:공고|공시|공개|공지|발표)")
_SHOP = re.compile(r"식당|맛집|카페|음식점|주점|레스토랑|국밥|메뉴|음식\s*맛|디저트|개별\s*매장|매장|상점|숙소|호텔")
_ESTATE = re.compile(r"부동산|매매|전세|월세|분양|오피스텔|임대\s*매물|(?:아파트|사무실|원룸|상가)\s*(?:매물|임대|입주)")
_GAME = re.compile(r"홈런|역전승|승리|완승|승패|우승|타자|선수|대표팀|골키퍼|득점|세트리스트|앙코르|노래|경기(?:는|가|의\s*결과)|공연(?:은|이|\s*내용)")
_VENUES = {"gocheok-dome", "world-cup-stadium", "jangchung-arena"}
_VENUE_AMENITY = re.compile(r"좌석|관람석|객석|매표소|화장실|출입구|관람\s*시야")
_NEAR = re.compile(r"근처|인근|주변|맞은편|(?:바로\s*)?옆|건너편|주소|도보\s*\d+분")
_HIRING = re.compile(r"채용|구인|구직|알바|아르바이트|직원\s*(?:모집|구함|구해)|일자리|인력[을를]?\s*모집")
_STAFF = re.compile(r"관리|운영|시설|환경\s*미화|안전\s*요원|공단|직영")
_PROMO = re.compile(r"할인|판매|홍보|체험단|광고|매물|분양|협찬|쿠폰")
_FACT = re.compile(r"공지|공고|안내(?:문|한다|합니다|할|$|\s)|통제|휴장|휴관|휴무|개장|개통|운영\s*시간|"
                   r"점검|정비\s*예정|접수\s*(?:기간|시작)|취소|운행\s*재개|접수한다|시행|"
                   r"요금\s*(?:인상|인하|변경)|사고\s*(?:발생|접수)|입장[을이]?\s*시작|위치한다|개최|"
                   r"(?:확대|도입|변경|신설|연장)(?:될|된다|한다|했다|합니다|할\s*예정)|(?:행사|축제)\s*일정")

# Attribute words let a heading carry its target across an intervening off-topic clause.
_ASPECTS = {
    "청결·환경": re.compile(r"청결|악취|냄새|쓰레기|풍경|수질|화장실|환경"),
    "안전·조명": re.compile(r"조명|안전|가로등|야간|방범|횡단보도"),
    "이동·접근": re.compile(r"산책로|보행|통행|통제|동선|휠체어|출입구|교통|도로|포트홀|노면"),
    "시설·좌석": re.compile(r"좌석|관람석|객석|시야|안내판|편의시설|벤치|차체|설비"),
    "대여·배차": re.compile(r"대여|반납|거치대|배차|탑승|대기시간"),
    "운영·서비스": re.compile(r"관리|인력|운영|응대|안내|요금|예약|매표|공사|정비|접수"),
}
# Service names such as "주차장" or "공동구" alone do not establish the operator.
_OPERATOR_SERVICES = {
    "expressway-service", "road-work-claims", "construction-supervision",
    "utility-tunnel", "waterworks", "public-parking", "other-traffic",
}
_AGENCY = re.compile(r"서울\s*시설\s*공단")
_SEOUL_ROAD = re.compile(r"서울|한남|서초|양재|잠원|반포")
_FOREIGN_CITY = r"(?:부산|대구|대전|광주|인천|울산|제주|수원|성남|고양|창원|청주|포항|천안)"
_NON_SEOUL_OPERATOR = re.compile(_FOREIGN_CITY + r"(?:광역)?시?(?:립|영|의)?\s*(?:장애인\s*콜택시|공영\s*주차장|어린이\s*대공원|글로벌\s*센터)")
_DISTRICT_AGENCY = re.compile(r"[가-힣]+구\s*(?:시설\s*(?:관리)?|도시\s*관리)\s*공단")
_DISTANCE = re.compile(r"\(\s*\d+(?:\.\d+)?\s*(?:km|m|분)\s*\)", re.IGNORECASE)
_FUNERAL_LOCATION = re.compile(r"부친상|모친상|\[부고\]|빈소|발인")

# Favor evaluative expressions over words like '사고', '대기' and '안전 점검'
# which routinely occur in factual notices. Longest negative compounds go first.
_TONE = re.compile(
    r"(?P<negative>불만족|불친절|불편|불안|불만|불쾌|부실|실망|아쉽|(?<!놓치면 )아쉬|최악|(?<![가-힣])별로|나쁘|나빴|나쁜|"
    r"위험(?:하|해|했|한)|불결|더럽|더러[워웠운]|지저분|시끄[러럽]|엉망|(?<!부)고장|파손|방치|부족|악취|"
    r"혼잡(?:하|해|했)|비싸|비쌌|좁|어둡|어두[워웠운]|느리|느렸|힘들|힘든|어렵|어려[워웠운]|"
    r"짜증|답답|무거[워웠운]|지쳤|(?<![가-힣])안\s*(?:돼|됐|된다|됩니다|되네)|너무\s*길)"
    r"|(?P<positive>깨끗|깔끔|쾌적|청결(?:하|해|했|한)|만족|친절|편리|편안|편[하했해한함합]|"
    r"좋[아았으은다네더고지습]|좋(?=지만)|최고(?!\s*\d|\s*수준|층|\s*(?:트래픽|기록|매출|시청률|동시|기온|경쟁률|속도|가격|높이))|훌륭|멋지|멋졌|아름다|아름답|예쁘|예뻤|"
    r"(?<!포상)추천(?!\s*(?:해\s*주|부탁|기준|서|좀))|맘에\s*(?:들|듦|든)|마음에\s*(?:들|듦|든)|신세계|강추|고마[워웠운]|감사(?:하|해|했|합)|저렴|넉넉|밝아|넓|안전(?:하|해|했|한|합)|신속|시원|상쾌)"
)
_NEGATION_AFTER = re.compile(r"^(?:하)?지(?:는|도|가)?\s*(?:않|못)|"
                             r"^(?:감|함)?[이가은는도]?\s*(?:거의\s*)?없")
_PREVENTION = re.compile(r"^[을를의]?\s*(?:예방|방지|대비)")


@lru_cache(maxsize=128)
def _names_pattern(names):
    # Search text as-is so all quotes remain exact source substrings.
    phrases = [r"\s*".join(map(re.escape, "".join(word.split())))
               for word in sorted(set(names), key=len, reverse=True) if word]
    return re.compile("|".join(phrases) or r"(?!)", re.IGNORECASE)


@lru_cache(maxsize=64)
def _facility_pattern(facility):
    # Search terms change with tuning; the names that identify a facility are configured separately.
    return _names_pattern((facility.name, *facility.aliases, *facility.match_names))


@lru_cache(maxsize=64)
def _other_facilities(target_id):
    names = [name for f in list_facilities() if f.id not in {target_id, "seoul-facilities"}
             for name in (f.name, *f.aliases)]
    return _names_pattern(tuple(names))


def _aspect(text):
    return next((name for name, pattern in _ASPECTS.items() if pattern.search(text)), None)


def _passages(field):
    start = 0
    for boundary in [*_SENTENCE_END.finditer(field), None]:
        end = boundary.start() if boundary else len(field)
        sentence = field[start:end].strip()
        mark = boundary.group() if boundary else ""
        start = boundary.end() if boundary else len(field)
        parts = [part.strip() for part in _BREAK.split(sentence) if part.strip()]
        if not parts:
            continue
        last_is_question = bool(_ASKING.search(parts[-1]))
        asking = "?" in mark or "？" in mark or last_is_question
        for part in parts[:-1]:
            yield part, bool(_ASKING.search(part) or (asking and not _OBSERVED.search(part)))
        yield parts[-1], asking


# "따릉이(자전거)나 킥보드를 타야겠다", "청계천이나 광화문 쪽": the facility is an alternative;
# the clause is about something else.
_ASIDE = re.compile(r"^(?:\([^)]*\))?\s*(?:이나|나|이라도|라도|대신|말고)(?![가-힣])")


def _subject_match(pattern, part):
    """The first mention that is the clause's subject, skipping alternatives."""
    return next((m for m in pattern.finditer(part) if not _ASIDE.match(part[m.end():])), None)


def _exclusion(clause, named_end, facility_id):
    hiring = _HIRING.search(clause)
    if (_NON_SEOUL_OPERATOR.search(clause) and not _AGENCY.search(clause)) or (
            facility_id == "seoul-facilities" and _DISTRICT_AGENCY.search(clause) and named_end is None):
        return "other_target"
    if _SHOP.search(clause) or _ESTATE.search(clause):
        if hiring:
            return "unrelated_recruitment"
        if _PROMO.search(clause) or _ESTATE.search(clause):
            return "unrelated_promotion"
        return "location_only" if _NEAR.search(clause) else "other_target"
    if _GAME.search(clause):
        return "other_target"
    if named_end is not None and (_DISTANCE.match(clause[named_end:]) or (
            _NEAR.search(clause[named_end:]) and not _aspect(clause))):
        return "unrelated_recruitment" if hiring else "location_only"
    return None


def classify_scope(facility, post):
    """Return attributable clauses and exclusions with their original context."""
    fields = list(dict.fromkeys([post.title, post.snippet]))
    text = " ".join(fields)
    if facility.id == "memorial-facilities" and _FUNERAL_LOCATION.search(text) and re.search(r"장지|장례식장", text):
        # A funeral listing identifies the burial site, unless it also discusses the service.
        if not re.search(r"예약|운영|시설\s*이용|관리|직원|불편|안내\s*서비스", text):
            return [], [("location_only", next(field for field in fields if _FUNERAL_LOCATION.search(field)))], []
    own = _facility_pattern(facility)
    anchored = bool(own.search(text))
    if facility.id in _OPERATOR_SERVICES and not _AGENCY.search(text):
        anchored = False
    if facility.id == "gyeongbu-seoul" and not _SEOUL_ROAD.search(text):
        anchored = False

    clauses, excluded, questions = [], [], []
    focus = False
    venue_context = False
    career_context = False
    other = _other_facilities(facility.id)
    for field in fields:
        for part, asking in _passages(field):
            match = _subject_match(own, part)
            named = bool(match) and anchored
            foreign = bool(other.search(part))
            rejection = _exclusion(part, match.end() if match else None, facility.id)
            career = _CAREER.search(part)
            if career and not rejection and not (not asking and _STAFF_NOTICE.search(part)):
                service = _SERVICE_SUBJECT.search(part, career.end())
                if service is None and ("기사님" in part or "승객" in part or "이용객" in part):
                    service = _CAREER_INTERACTION.search(part, career.end())
                if service is None or asking:
                    rejection = "employment"
                else:
                    # Quote the impact on the user separately from a worker's conditions.
                    part = part[service.start():]
            if rejection or foreign:
                # A clause naming several facilities cannot support one on its own.
                if rejection or not named:
                    excluded.append((rejection or "other_target", part))
                # A game review can change to a review of the venue's seats.
                venue_context = (facility.id in _VENUES and bool(_GAME.search(part))
                                 and not foreign and (named or focus or venue_context))
                career_context = rejection == "employment" and not foreign and (named or focus or career_context)
                focus = False
                continue
            if (named or focus or (venue_context and _VENUE_AMENITY.search(part))
                    or (career_context and _SERVICE_SUBJECT.search(part))):
                passages = questions if asking else clauses
                if part not in passages:
                    passages.append(part)
                focus = True
                career_context = False
    if questions or any(reason == "employment" for reason, _ in excluded):
        # A subject-only headline ("장애인콜택시 추천") is not independent testimony.
        clauses = [c for c in clauses if _ASSERTED.search(c) or _OBSERVED.search(c) or _STAFF_NOTICE.search(c)]
    if any(reason == "employment" for reason, _ in excluded):
        # A generic "추천합니다" headline may recommend the job discussed in the body.
        clauses = [c for c in clauses if _SERVICE_SUBJECT.search(c) or _aspect(c) or _STAFF_NOTICE.search(c)]
    return clauses, excluded, questions


def target_clauses(facility, post):
    """Return literal source passages suitable for facility-specific sentiment scoring."""
    return classify_scope(facility, post)[0]


# "대중교통 이용이 어려운 분", "보행상 심한 불편을 겪는": who a service is for, not a complaint.
_USER_DESCRIPTION = re.compile(r"(?:이용이|보행이|보행상|거동이|이동이)\s*(?:심한\s*)?$")
# "불편을 최소화했다", "좁은 우리에서 벗어나": a problem being solved is reported, not suffered.
_RESOLVED_AFTER = re.compile(r"^\S{0,3}\s*(?:\S{0,6}\s)?(?:최소화|해소|해결|개선|벗어나|사라|줄이|줄었|덜어|없애|없앤|낮추)")
# "차량이 크게 파손", "고장차량으로 서행": damage to a vehicle in an accident, not to the facility.
_VEHICLE_BEFORE = re.compile(r"(?:차량|차|범퍼|엔진룸|버스|트럭|승용차)(?:이|가|은|는|의)?\s*(?:크게\s*|일부\s*)?$")
_VEHICLE_AFTER = re.compile(r"^\s*(?:난\s*)?(?:차량|차로|차가|차는|차)")
# "예전에 더러운 물이 지금은 일급수로 바뀌었다": a past state set against the present.
_PAST_BEFORE = re.compile(r"예전|과거|옛날|한때|전에는")
_NOW_AFTER = re.compile(r"지금은|이제는|현재는|바뀌|달라|탈바꿈|되살아")


def _tones(clause, allowed=None):
    """Opinion signs in a clause; `allowed` limits them to tone matches starting at those offsets."""
    signs = {}
    for m in _TONE.finditer(clause):
        if allowed is not None and m.start() not in allowed:
            continue
        direction = m.lastgroup
        before, after = clause[:m.start()], clause[m.end():]
        if _PREVENTION.match(after) or (m.group() == "불편" and re.match(r"을\s*(?:드려|끼쳐)\s*죄송", after)):
            continue
        if direction == "negative" and (_USER_DESCRIPTION.search(before[-12:]) or _RESOLVED_AFTER.match(after[:16])
                                        or (m.group() in ("파손", "고장") and (_VEHICLE_BEFORE.search(before[-10:])
                                                                             or _VEHICLE_AFTER.match(after[:6])))
                                        or (_PAST_BEFORE.search(before[-20:]) and _NOW_AFTER.search(after[:30]))):
            continue
        prefixed = re.search(r"(?:^|\s)(?:안|못)\s*$", before)
        # Match the inflection following the dictionary stem, including 좋지 않다.
        suffixed = _NEGATION_AFTER.match(after) or (m.group().endswith("지") and re.match(r"(?:는|도)?\s*않", after))
        if bool(prefixed) != bool(suffixed):
            direction = "negative" if direction == "positive" else "positive"
        start = prefixed.start() if prefixed else m.start()
        end = m.end() + (suffixed.end() if suffixed else 0)
        signs.setdefault(direction, (start, end))
    if len(signs) < 2:
        return {key: clause for key in signs}
    # When both opinions share one grammatical clause, quote disjoint substrings.
    (first, (_, end)), (second, (start, _)) = signs.items()
    boundary = re.search(r"\s+", clause[end:start])
    cut = end + boundary.start() if boundary else start
    return {first: clause[:cut].strip(), second: clause[cut:].strip()}


def _reply(relevance, sentiment, aspect, reason, citations, excluded=None):
    return {
        "relevance": relevance, "sentiment": sentiment, "aspect": aspect, "reason": reason,
        "exclusion_reason": excluded,
        "evidence": [{"quote": quote, "polarity": direction} for direction, quote in citations],
    }


# Words that tie an evaluation to the facility's own services rather than a nearby subject.
_ANCHOR_WORDS = re.compile(r"좌석|시야|화장실|주차장|동선|매점|출입구|산책로|물길|수질|조명|대여소|반납|배차|"
                           r"대기\s*시간|예약|기사님|노면|램프|직원")
_TONE_WINDOW = 20
_VISIT = re.compile(r"후기|이용|방문|다녀|타\s*봤|직관|첫\s*경험")
_FIRSTHAND = re.compile(r"(?:이용해|타|가)\s*봤|다녀왔|다녀\s*왔|방문했|직관\s*(?:했|후기)")
DEFAULT_UNSPECIFIED = "irrelevant"


# Praise is stated ("쾌적했습니다", "맘에 듦"); an attribute ("쾌적한 환경", "쾌적한 돔구장") is description.
_ATTRIBUTIVE = re.compile(r"^(?:하|스러|로|롭)?(?:한|운|은|던|는(?![데지가])|ㄴ)\s*[가-힣A-Za-z]")


# "좁은 거리", "어두운 톤의 전시실", "어두워지고": a description of a place or the hour, not a complaint.
# A predicate with a bound noun ("좁은 걸로 유명", "좁은 편") stays a complaint.
_DESCRIPTIVE_NEGATIVE = re.compile(r"좁|어둡|어두[워웠운]")


def stated(clause, match):
    """False for praise that only describes a noun; negated or predicated praise is stated."""
    after = clause[match.end():match.end() + 8]
    if match.lastgroup != "positive":
        if not _DESCRIPTIVE_NEGATIVE.fullmatch(match.group()):
            return True
        if match.group().startswith("어두") and after.startswith("지"):
            return False
        following = clause[match.end():match.end() + 16]
        if re.match(r"^[은운]?\s*(?:걸|것|게|편|데)", following):
            return True
        if match.group()[-1] in "운은" and re.match(r"\s*[가-힣A-Za-z]", after):
            return False
        return not _ATTRIBUTIVE.match(after)
    if _NEGATION_AFTER.match(after) or (match.group().endswith("지") and re.match(r"(?:는|도)?\s*않", after)):
        return True
    # "정말 시야가 좋은…": a snippet cut after an adnominal ending leaves the noun unknown.
    if match.group()[-1] in "은운한던" and not after.strip():
        return False
    # "걷기 좋은 겨울": the matched stem already carries the adnominal ending.
    if match.group()[-1] in "은운한던" and re.match(r"\s+[가-힣A-Za-z]", after):
        return False
    return not _ATTRIBUTIVE.match(after)


# What a visitor can actually rate in a blog or café post: seats, toilets, paths, rentals, waiting.
_REVIEW_ATTR = re.compile(
    r"좌석|시야|자리|구역|외야|내야|플로어|화장실|주차|동선|입장|퇴장|출입구|매점|먹거리|냉방|난방|에어컨|의자|계단|"
    r"엘리베이터|에스컬레이터|산책로|보행로|산책|물길|수질|악취|냄새|조명|야경|단풍|분수|동물원|놀이기구|잔디|쓰레기|"
    r"청소|관리|시설|대여|반납|대여소|거치대|(?<![가-힣])자전거|안장|브레이크|정기권|요금|이용권|앱|배차|대기|예약|기사님|"
    r"휠체어|이용하기|이용이|탑승|승차|하차|풍경|경치|전망|도로|차선|노면|포트홀|정체|막히|막혀|밀리|밀려|진입|램프|터널|상가|통로|넓|좁")
# Feelings about the weather or the day, not the facility.
_NOT_FACILITY = re.compile(r"(?:날씨|하늘|햇살|바람|기분|하루|공기|날이|날도|날은)\S{0,4}\s*\S{0,6}$")
# In blogs "추천" closes list posts and "감사" thanks people; neither rates the facility.
_SOCIAL_SKIP = re.compile(r"추천|감사|고마")
# Recurring blog boilerplate: "함께 읽으면 좋은 글", "같이 보면 좋은".
_BOILERPLATE = re.compile(r"(?:읽으면|보면|가면|하면)\s*$")
# A tone inside a condition ("고장 시", "어렵거나", "막히면") describes a case, not an experience.
_HYPOTHETICAL = re.compile(r"^\S{0,2}(?:거나|으면|면\s|ㄹ\s*때|을\s*때|\s*시(?![가-힣])|시에|경우|므로)|^\s*대로")
# Another noun with its particle between the facility and the tone takes over as the subject.
_OTHER_SUBJECT = re.compile(r"#|[가-힣]{2,}(?:이|가|도|은|는|을|를)\s")
_REVIEW_WINDOW = 12
# Channels whose clause tones must rate the facility itself (see _reviewed).
_REVIEWED_CHANNELS = ("blog", "cafe")
# A reported verdict in a news clause: a quotation or a word of reception.
_VOICE = re.compile(r"[“”\"‘’']|만족|호평|호응|반응|인기|칭찬|감탄|엄지|좋은\s*(?:예|평가|사례)|훌륭|후기|직접\s*(?:타|달려|가|이용)|가\s*보니|해\s*보니")
_SUBJECT_WINDOW = 10


# "산책하기에도 좋다", "들러 보는 일정도 좋다": a suggestion added to an event or shop post, not an experience.
_SUGGESTION = re.compile(r"(?:기에도|는\s*것도|일정도|코스도|들르기에도|가기에도|보기에도)\s*$")
# Traffic flow on a road that a travel, drive or route post passes through.
_FLOW = re.compile(r"시원|쾌적|신속|편리|편[하했해한함합]|혼잡|막히|답답|원활")


# "산책하며 구경하기 좋아요", "산책을 이어가도 좋아요": a guide's recommendation, not an experience;
# the past tense reports one.
_RECOMMENDED = re.compile(r"(?:기|가도|와도|해도|어도|아도)\s*$")
# "예쁘게 찍었다": praise of a photo.
# Past tense or an exclamation on the tone reports an experience: "걷기 좋았다", "출근하기 좋네요".
_PAST = re.compile(r"[았었였했웠뻤졌네더]|.[았었였네더]")
_PHOTO_AFTER = re.compile(r"^게\s*(?:찍|나왔|나와|담)")


def reviewed_tones(facility, clause, attribute_only=False, passing=False):
    """Offsets of the tones that give a visitor's verdict: a tone on a rated attribute, or on the
    facility name as its subject. `passing` marks a road that the post only passes through (its
    title names something else); there the flow of traffic on the way is not a verdict on the road."""
    names = [n for n in _facility_pattern(facility).finditer(clause) if not _ASIDE.match(clause[n.end():])]
    attrs = list(_REVIEW_ATTR.finditer(clause))
    found, verdict = set(), False
    for t in _TONE.finditer(clause):
        before = clause[max(0, t.start() - 14):t.start()]
        after = clause[t.end():t.end() + 8]
        if (not stated(clause, t) or _SOCIAL_SKIP.match(t.group()) or _NOT_FACILITY.search(before)
                or _BOILERPLATE.search(before) or _HYPOTHETICAL.match(after)
                or _SUGGESTION.search(before) or (passing and _FLOW.match(t.group()))
                or (t.lastgroup == "positive" and ((_RECOMMENDED.search(before) and not _PAST.match(t.group()[-1] + after)
                                                    and "언제" not in before)
                                                   or _PHOTO_AFTER.match(after)))):
            continue
        found.add(t.start())
        if any(abs(a.start() - t.start()) <= _REVIEW_WINDOW and not (a.start() < t.end() and t.start() < a.end())
               for a in attrs) or (not attribute_only and any(
                0 <= t.start() - n.end() <= _SUBJECT_WINDOW and not _OTHER_SUBJECT.search(clause[n.end():t.start()])
                for n in names)):
            verdict = True
    # Once one tone rates the facility, the clause's other stated tones belong to the same review.
    return found if verdict else set()


def _reviewed(facility, clause, attribute_only=False, passing=False):
    return bool(reviewed_tones(facility, clause, attribute_only, passing))


def _attached(facility, clause, titled=False, social=False):
    """Count a tone next to the facility name or one of its service words. A clause without the
    name continues the subject only when the headline is about the facility.

    Blog and café writers attach feelings to their day, events and shops; there a tone must rate
    an attribute of the facility or the facility itself."""
    if social:
        from .screen import _ROADS
        return _reviewed(facility, clause, passing=facility.id in _ROADS and not titled)
    names = [m.start() for m in _facility_pattern(facility).finditer(clause)]
    tones = [t for t in _TONE.finditer(clause) if stated(clause, t)]
    if not tones:
        return False
    if titled and not names:
        return True
    anchors = names + [m.start() for m in _ANCHOR_WORDS.finditer(clause)]
    return any(abs(a - t.start()) <= _TONE_WINDOW for a in anchors for t in tones)


# Service names such as 공영주차장 identify the agency's business only with the agency or one of
# the agency-run sites in the text.
_OPERATOR_SITES = {
    "public-parking": re.compile(r"(?:종묘|세종로|천호역|영등포|동대문|서울)\s*(?:시\s*)?(?:시내\s*)?공영\s*주차장"),
}


def _anchored(facility, text):
    if not _facility_pattern(facility).search(text):
        return False
    if facility.id not in _OPERATOR_SERVICES:
        return True
    site = _OPERATOR_SITES.get(facility.id)
    return bool(_AGENCY.search(text) or (site and site.search(text)))


class LocalModel:
    model_id = "local/rules-v9"
    prompt_version = "rules-v9"

    def predict(self, facility, post):
        from .screen import screen, traffic_fact

        fields = list(dict.fromkeys(f for f in (post.title, post.snippet) if f.strip()))
        decision, mentions = screen(facility, post, _facility_pattern(facility), _anchored(facility, " ".join(fields)))
        if decision is not None:
            return decision
        clauses, excluded, questions = classify_scope(facility, post)
        titled = bool(_facility_pattern(facility).search(post.title))
        allowed = None
        if post.channel in _REVIEWED_CHANNELS:
            from .screen import _ROADS
            passing = facility.id in _ROADS and not titled
            allowed = {c: reviewed_tones(facility, c, passing=passing) for c in clauses}
            attached = [c for c in clauses if allowed[c]]
        else:
            attached = [c for c in clauses if _attached(facility, c, titled)]
        reply = self.predict_scoped(facility, attached, excluded, questions, voiced=post.channel == "news",
                                    allowed=allowed)
        if reply["sentiment"] is not None:
            return reply
        if questions and reply["relevance"] == "related":
            return reply
        # News often lists several roads in one sentence; that is not a different target.
        if reply["relevance"] == "irrelevant" and reply["exclusion_reason"] != "other_target":
            return reply
        if fact := traffic_fact(post, _facility_pattern(facility)):
            return _reply("related", "neutral", _aspect(fact.string), "시설 운영·교통 상황에 관한 사실을 전달합니다.",
                          [("context", fact.group())])
        if reply["relevance"] == "irrelevant":
            return reply
        quote = mentions[0][1].group() if mentions else fields[0][:60]
        # A visit report headed with the facility whose stance is cut off by the snippet.
        bare_title = len(_facility_pattern(facility).sub("", post.title).strip()) <= 4
        visited = post.channel != "news" and any(_FIRSTHAND.search(field) for field in fields)
        if DEFAULT_UNSPECIFIED == "held" or visited or (titled and (_VISIT.search(post.title) or bare_title)):
            return _reply("related", None, None, "시설은 언급됐지만 평가 방향을 확인할 근거가 부족합니다.", [("context", quote)])
        return _reply("irrelevant", None, None, "시설명이 등장하지만 시설을 평가하거나 안내하는 내용이 없습니다.",
                      [("context", quote)], "location_only")

    def predict_scoped(self, facility, clauses, excluded, questions, voiced=False, allowed=None):
        signs = {}
        fact = None
        for clause in clauses:
            for direction, quote in _tones(clause, allowed.get(clause) if allowed else None).items():
                # News praise is the writer's description unless someone's verdict is reported.
                if voiced and direction == "positive" and not _VOICE.search(clause):
                    continue
                signs.setdefault(direction, quote)
            if fact is None and (_FACT.search(clause) or (_HIRING.search(clause) and _STAFF.search(clause))):
                fact = clause

        if signs:
            sentiment = "mixed" if len(signs) == 2 else next(iter(signs))
            aspect = _aspect(" ".join(signs.values()))
            descriptions = {"positive": "긍정 표현", "negative": "불만이나 불편 표현", "mixed": "긍정과 부정 표현"}
            return _reply("related", sentiment, aspect, f"{facility.name} 관련 구절에서 {descriptions[sentiment]}을 확인했습니다.",
                          signs.items())
        if fact:
            return _reply("related", "neutral", _aspect(fact), "시설 운영이나 이용에 관한 사실을 전달합니다.", [("context", fact)])
        if excluded and (not clauses or not any(_aspect(c) for c in clauses)):
            # A bare facility mention in the headline cannot outweigh a specific foreign target.
            reason, quote = next((e for e in excluded if e[0].startswith("unrelated_") or e[0] == "employment"), excluded[0])
            if reason == "employment":
                return _reply("irrelevant", None, None, "글에서 묻거나 평가하는 대상은 취업·근무 조건입니다.",
                              [("context", quote)], "other_target")
            descriptions = {"unrelated_recruitment": "주변 업체의 구인·구직을 다룹니다.",
                            "unrelated_promotion": "다른 상품·매물·서비스의 홍보를 다룹니다.",
                            "location_only": "시설명은 다른 장소의 위치를 설명합니다.",
                            "other_target": "글에서 평가하는 대상이 지정 시설과 다릅니다."}
            return _reply("irrelevant", None, None, descriptions[reason], [("context", quote)], reason)
        if questions:
            question = next((q for q in questions if _ASKING.search(q)), questions[-1])
            return _reply("related", None, _aspect(question), "시설에 관한 질문이나 요청만으로는 평가 방향을 확인하기 어렵습니다.",
                          [("context", question)])
        if clauses:
            return _reply("related", None, _aspect(clauses[0]), "시설은 언급됐지만 평가 방향을 확인할 근거가 부족합니다.",
                          [("context", clauses[0])])
        return _reply("uncertain", None, None, "제목과 요약에서 해당 시설을 평가하는 구절을 특정하기 어렵습니다.", [])
