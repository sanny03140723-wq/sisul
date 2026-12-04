"""Document-level screening that runs before clause sentiment.

Search results are dominated by posts that only borrow a facility name: estate ads that
praise road access, game reports from a venue, obituaries naming a crematorium, or
results that matched one word of a two-word query. Each check below returns a reply
for the shared validator or None to let the clause rules decide.

Order matters. Genres that never concern the facility are checked first, then issues the
dashboard must surface, then official announcements, and last the genres whose words also
occur in genuine reports about a venue (games, trials, car reviews).
"""
from __future__ import annotations

import re

# --- where a mention does not refer to the managed facility -----------------------
_ADDRESS = re.compile(r"^\s*\d+(?:-\d+)?(?:번?길|번지)?(?=[\s,.)\]·]|$)|^\d+(?:번?길)")
_NAME_SUFFIX = re.compile(r"^\s*(?:역|점|사거리|교차로|칼럼)(?![가-힣])|^처럼|^\s*(?:같은|만큼|처럼)\s|^\s*과\s*같은|^(?:지하도로|지하차도\s*민자)|^\s*(?:를|을)?\s*기준으로")
_REGION = (r"(?:부산|대구|인천|광주|대전|울산|세종|경기도?|의정부|구리|성남|고양|수원|용인|여수|경주|제주|창원|전주|"
           r"천안|파주|김포|하남|남양주|광명|포천|양주|동두천)")
_REGION_BEFORE = re.compile(_REGION + r"(?:시|도|의|에서도?|에서는|\s)?\s*$")
_SECTION = {
    # The agency manages only part of these roads; other stretches belong to other operators.
    "gyeongbu-seoul": (re.compile(r"한남|반포|서초|양재|잠원|강남"), None),
    "umyeonsan-ro": (None, re.compile(r"과천|상하벌|막계")),
    "yangjae-daero": (None, re.compile(r"둔촌|강동|방이|송파|천호|길동|명일")),
    "seobu-expressway": (None, re.compile(r"지하\s*도로|철산|광명\s*대교|오목교|목동교|신정교|평면화|영등포.{0,2}금천")),
    "eonju-ro": (None, re.compile(r"신사동|압구정|논현|역삼|도곡|학동|도산|청담|선릉|삼성동|건설회관|매봉|영동\s*3교|대치")),
}
# Other operators' stretches named right next to the road ("의정부 구간", "구리시 동구릉 인근").
_SECTION_NEAR = {
    "dongbu-expressway": re.compile(r"의정부(?!\s*(?:방면|방향|쪽))"),
    "bukbu-expressway": re.compile(r"구리(?:시|\s*구간)|동구릉"),
    "gangnam-ring": re.compile(r"봉천|서초\s*터널|관악\s*터널"),
}
_REQUIRED = {
    "global-center": re.compile(r"서울\s*글로벌\s*센터"),
    "road-alliance": re.compile(r"도로\s*인프라"),
    "road-work-claims": re.compile(r"포트홀|도로\s*파손|낙하물|도로\s*결함|공사\s*정보\s*(?:제공|공개|알림|서비스)"),
    "construction-supervision": re.compile(r"서울\s*시설\s*공단.{0,60}(?:공사\s*감독|공사\s*관리|감독)|공사\s*감독.{0,60}서울\s*시설\s*공단"),
    "utility-tunnel": re.compile(r"공동구(?!\s*주택|현관)"),
    "waterworks": re.compile(r"상수도|수도\s*사업소|동파"),
}
# Facilities covered by their own entries; another facility's story is not this one's.
_OWNED_ELSEWHERE = {
    "other-traffic": re.compile(r"따릉이|공공\s*자전거|장애인\s*콜\s*택시|산분장|장사\s*시설|추모|승화원|개인\s*정보"),
    "road-work-claims": re.compile(r"따릉이|개인\s*정보|장애인\s*콜\s*택시|육교\s*감사"),
    "expressway-service": re.compile(r"공영\s*주차장|거주자\s*우선|환승\s*주차"),
}
_ROADS = {"olympic-daero", "dongbu-expressway", "gangbyeonbuk-ro", "seobu-expressway", "eonju-ro", "bukbu-expressway",
          "naebu-ring", "gukhoe-daero", "yangjae-daero", "gyeongbu-seoul", "umyeonsan-ro", "gangnam-ring",
          "expressway-service"}
# Facilities defined as the agency's own business, where another agency's name means another subject.
_AGENCY_DEFINED = {"seoul-facilities", "expressway-service", "road-work-claims", "construction-supervision",
                   "utility-tunnel", "waterworks", "public-parking", "other-traffic", "underground-shops"}
_OTHER_AGENCY = re.compile(
    r"(?:[가-힣]{1,4}구|부산|인천|대구|대전|광주|울산|창원|성남|고양|수원|용인|김포|하남|구리)"
    r"\s*(?:시설|도시)\s*(?:관리\s*)?공단|물재생시설공단|도로교통공단|건강보험공단|국가철도공단|한국도로공사")
_AGENCY_SUBJECT = re.compile(r"서울\s*시설\s*공단(?:은|이|과|\(|,|\s*이사장)")
# A headline about another region's mobility service, with no word of Seoul.
_REGION_TITLE = re.compile(_REGION + r"(?:시|도|의|도|은|는|에서)?(?![가-힣])")
_OTHER_REGION_TAXI = re.compile(r"나드리콜|두리발|동행콜|휠체어\s*택시|업GO|(?<![가-힣])헤이드")

# --- genres that never concern the facility ---------------------------------------
_EARLY = [
    ("obituary", "부고·장례 안내입니다.", re.compile(
        r"(?<![가-힣])부고|빈소|발인|별세|향년|[모부]친상|장인상|빙모상|명복을|조문|장례식장|입관")),
    ("job", "채용·시험 준비 글입니다.", re.compile(
        r"채용\s*(?:공고|정보|일정|시험)|NCS|공기업\s*(?:준비|취업|도전|난이도|합격|면접|채용)|자소서|자기소개서|필기\s*시험|면접\s*(?:후기|질문|복기|준비)|"
        r"합격\s*(?:후기|수기)|공채|서류\s*전형|기술사|시험\s*문제")),
    ("business", "업체·상품 홍보 글입니다.", re.compile(
        r"할인\s*코드|아고다|부킹닷컴|예약\s*문의|상담\s*문의|문의\s*(?:주세요|바랍니다)|010-?\d|오픈\s*채팅|카톡\s*상담|"
        r"변호사|선임|법무\s*법인|법률\s*사무소|한의원|한방\s*병원|정형외과|도수\s*치료|웨딩\s*홀|예식장|스드메|"
        r"맛집|숙소|호텔|펜션|게스트\s*하우스|시공점|PPF|썬팅|틴팅|탁송|대리\s*운전|렌터?카|회원권|소량\s*제작|"
        r"필라테스|헬스장|학원|과외|이사\s*업체|용달|인테리어|최저가|쿠폰|체험단|협찬|골프|주유소|출장\s*(?:타이어|정비)|"
        r"양도합니다|양도\s*불가\s*구장|용병\s*모집|구장\s*양도|도매\s*시장|거래처|납골당|수목장|묘지\s*이장|파묘|유택동산|"
        r"혁신\s*제품|조달청|솔루션\s*(?:기업|업체)|(?<!장애인)(?<!장애인\s)콜\s*택시\s*(?:예약|운행|홍보|요금)|대형\s*(?:콜)?택시|공항\s*(?:택시|픽업)|"
        r"메가박스|CGV|롯데시네마|IMAX|개봉작|대리\s*기사|운전\s*연수|도배|시공\s*현장|스카이차|고소\s*작업|"
        r"출장\s*(?:정비|수리|작업)|타이어\s*(?:교체|매장|작업)|룸\s*미러|블랙박스|제품\s*후기|내돈내산|고시원|원룸텔|셰어\s*하우스|돌잔치|공동\s*구매")),
    ("history", "과거 회고 글입니다.", re.compile(
        r"그때\s*그\s*시절|옛날\s*(?:사진|모습)|옛\s*모습|과거\s*사진|\d{4}년대\s*(?:모습|사진|풍경)|판자촌")),
]
_ESTATE_STRONG = re.compile(r"분양|모델하우스|청약|매물|경매|타경|임장|오피스텔|시세|평형|초품아|역세권|공인중개|갭\s*투자|"
                            r"뉴타운|거주\s*후기|\d[\d,]*\s*가구\s*공급|도심\s*복합\s*(?:사업|후보지)")
_ESTATE_WEAK = re.compile(r"재건축|재개발|매매|전세|월세|입주|입지|부동산|단지|아파트|주거|집값|투자|\d+\s*(?:가구|세대)|수주|시공사|공정률")
# Road access advertised for a home, office or venue: the road is a selling point, not reviewed.
_ACCESS = re.compile(r"교통망|접근성|진입(?:이|도)?\s*(?:편리|용이|수월|편해|편하)|진출입(?:이|도)?\s*(?:편|용이|수월)|"
                     r"진입하기\s*(?:편리|좋|쉽|편해|편하)|인접(?:으로|해서?|한)?\s*(?:교통\s*)?편리|찾기\s*쉽|교통(?:이|도)?\s*편리|"
                     r"가까(?:워|움|운|이)|사통팔달|도로망|이동(?:이|도)?\s*(?:편리|수월)|(?:이용|타기)(?:가|하기)?\s*편리")

# --- genres whose words also occur in genuine reports about a venue --------------
_LATE = [
    ("event", "경기·공연·행사 내용을 다룹니다.", re.compile(
        r"(?:V|K|KBO)\s*-?\s*리그|세트\s*스코어|프로\s*(?:야구|배구|농구)|득점|홈런|(?<![가-힣])타자(?![가-힣])|투수|"
        r"(?<!공사\s)(?<!공사)감독(?:은|이|의|대행)|선수|(?<![가-힣])구단|연패|연승|우승|준결승|결승전|개막전|콘서트|"
        r"(?<![가-힣])공연(?:을|이|은|장|\s*후기)|팬\s*(?:미팅|콘)|앙코르|세트\s*리스트|레드\s*카펫|시상식|"
        r"\[\s*(?:포토|ET포토|사진|화보)\s*\]|MMA|격투|블랙\s*컴뱃|트로피|아이돌|(?<![가-힣])콘(?![가-힣])|"
        r"페스티벌|빛\s*초롱|패션\s*쇼|전시회|박람회|봉사\s*활동|플리마켓|행사를?\s*(?:열|개최|진행)|"
        r"방송(?:된|에서)|예능|드라마|출연|촬영지|마라톤|하프\s*코스|풀\s*코스|완주|러닝\s*크루|레이스|배번|"
        r"티켓팅|선예매|예매\s*(?:성공|일정|오픈)|회차|셋\s*리스트|떼창|굿즈")),
    ("race", "마라톤·달리기 대회 글입니다.", re.compile(
        r"마라톤|하프\s*(?:코스|완주|기록)|풀\s*코스|완주|러닝\s*크루|레이스|배번|서브\s*\d|\bPB\b|기록\s*단축|주로")),
    ("crime", "사건·재판 보도로 시설은 장소입니다.", re.compile(
        r"음주\s*운전|징역|집행\s*유예|법정\s*구속|선고|마약|검거|구속\s*영장|공판|재판부|피고인")),
    ("car", "차량·운전 후기로 시설 평가가 아닙니다.", re.compile(
        r"시승기?|연비|신차|차량\s*리뷰|드라이브\s*코스|바이크\s*투어|튜닝|DIY")),
    ("listicle", "명소·축제를 나열한 목록 글입니다.", re.compile(
        r"(?:BEST|TOP|베스트|탑)\s*\d|\d+\s*곳|총정리|한눈에|날짜순|명소|가볼\s*만한|가볼만한|데이트\s*(?:코스|장소)|"
        r"축제\s*(?:일정|정보|추천)|(?:\d+월|연말|겨울|크리스마스)\s*(?:축제|여행지|데이트|가볼)")),
    ("overseas", "해외·다른 지역 서비스를 다룹니다.", re.compile(
        r"후쿠오카|도쿄|오사카|교토|홋카이도|일본|타이베이|대만|뉴욕|런던|파리|싱가포르|방콕|다낭|하노이|홍콩|"
        r"챠리챠리|코난\s*마을|해외\s*여행")),
    ("travel", "여행·나들이 글에서 지나가는 장소입니다.", re.compile(
        r"여행\s*(?:코스|기록|일정)|가볼\s*만한|가볼만한|나들이|데이트\s*코스|브이로그|월말\s*후기|코스\s*추천")),
]
_DRILL = re.compile(r"훈련|점검|토론|회의|설명회|간담회|협약|워크숍")
_EVENT_AT = re.compile(r"^\s*(?:에서|서|일대에서|광장에서)\s*(?:열린|열리는|열렸|열릴|개최|진행|펼쳐|치러)")
# Venue use itself can be reviewed inside a game or concert post.
_AMENITY = re.compile(r"좌석|시야|화장실|주차|동선|매점|먹거리|입장|출입구|냉방|난방|천장|누수|의자|에스컬레이터|"
                      r"엘리베이터|계단|대기\s*줄|셔틀|관람석|객석|음향|산책로|물길|수질|악취|조명|대여소|반납|배차")

# --- issues the dashboard must surface ----------------------------------------------
_WEATHER_CLOSURE = re.compile(
    r"(?:침수|범람|물에\s*잠|물이\s*(?:차|찼)|물바다|잠겼|잠긴|폭우|호우|집중\s*호우|수위\s*(?:상승|올라|높아)|한강\s*수위|"
    r"강설|폭설|결빙|빙판|배수\s*(?:불량|미비|로가?\s*막)|배수\s*펌프\s*고장)")
_CLOSURE = re.compile(r"통제|막혀|막혔|진입\s*(?:금지|불가)|차단|잠겼|잠긴|고립|감금")
# Water on the road itself is damage; rain, snow or ice alone only explains a precautionary closure.
_FLOOD_DAMAGE = re.compile(r"침수|범람|물에\s*잠|물이\s*(?:차|찼)|물바다|잠겼|잠긴|배수\s*(?:불량|미비|로가?\s*막)|배수\s*펌프\s*고장|고립")
# Enforcement, inspection and repair stories name the hazard they deal with.
_MAINTENANCE = re.compile(r"단속|점검|정비|보수|교체|복구|수거|감지|진단|예방|대비|개선|설치|훈련|캠페인|신고하면|포상|미리|방지|사전")
# Words of a critical report: shortfalls, delays, complaints. They outweigh the plans a story mentions.
_CRITICAL = re.compile(r"저조|그쳐|회피|부실|늦은|불만|제대로\s*(?:했|안)|혼선|멈춘|질타|원성|하세월")
_RESOLVED = re.compile(r"해제|재개|정상화|복구\s*완료|소통\s*(?:이\s*)?원활|원활한\s*상태")
_DEFECT = re.compile(r"포[트토]홀|싱크홀|땅\s*꺼짐|균열|단차|붕괴|낙하물|떨어져\s*(?:차량|충격)|파손|파여|패인|타이어\s*(?:펑크|파손)|"
                     r"(?<!차량\s)(?<!차량)고장(?!\s*차량|차량)(?:난|나|으로|\s*\d|이\s*잦)|(?<!전력\s)(?<!전력)누수|결함|부식|철근\s*누락|보강\s*(?:부실|미흡)|끊어[지졌]|방치|"
                     r"(?:콘크리트|구조물|파편|덩어리)\S{0,6}\s*(?:더미|떨어|낙하|쾅)|개인\s*정보\s*유출|해킹|"
                     r"소음\s*(?:기준|피해|민원)|기준을?\s*초과|불법\s*전대|멈춰\s*서|멈추기도|멈춘|먹통|부실|빗물\s*새|물이\s*새|새는|샌다")
_CRITIC = re.compile(r"(?:의원|행정\s*사무\s*감사|감사원|국정\s*감사|시민\s*단체|비대위|주민들?(?:은|이)).{0,120}?"
                     r"(?:지적|촉구|비판|질타|규탄|부실|미흡|그쳐|그친|불과|방치|회피|저조|누락|소극적|교통\s*지옥|불편|요구|우려|"
                     r"문제(?:점)?(?:가|를|을)?\s*제기|체감\s*하지\s*못|게시되지\s*않|혼잡|피해|심각)")
# A headline that reports criticism by a council member or an audit.
_CRITIC_TITLE = re.compile(r"(?:의원|감사원|행정\s*사무\s*감사|국정\s*감사|국감|행감).{0,40}(?:촉구|지적|요구|비판|질타|개선|문제)|"
                           r"행정\s*사무\s*감사|감사원|국정\s*감사")
_CRITIC_PRAISE = re.compile(r"기쁘|감사드|환영|성과|완료|재탄생|개선됐")
_COMPLAINT = re.compile(r"(?:막히|막혀|막힘|막힌|밀리|밀려|밀림|정체|공사|포트홀|대기|배차|통제|품귀).{0,30}?"
                        r"(?:짜증|최악|(?<![가-힣])헬|지옥|욕\s*나|왜\s*왔|한심|답답|미치|미쳤|빡치|어이\s*없|기약\s*없|"
                        r"오지게|개\s*밀|댕\s*막|☠|너무\s*(?:밀|막|길)|죽겠)|교통\s*지옥|지옥\s*길|헬게이트|"
                        r"개\s*밀리|댕\s*막|지옥\s*길|너무\s*(?:막히|밀리)|막히더군|막히네|밀리네|품귀|"
                        r"막히더라|진짜\s*막|(?:차|길)\s*(?:진짜|너무)\s*(?:막|밀)|"
                        r"기약\s*없이\s*대기|대기\s*(?:시간)?\s*\d+\s*~?\s*\d*\s*시간|공급(?:이)?\s*(?:만성적으로\s*)?부족")
# Bloggers and café members describing congestion they sat in; reporters use the same words as facts.
_CITIZEN_JAM = re.compile(r"병목|극심한\s*정체|정체가\s*(?:너무|극심|심각)|막혀서|밀려서")
_PR = re.compile(r"서울\s*시설\s*공단(?:\s*\(\s*이사장[^)]*\))?\s*(?:은|는)\s|공단(?:은|측은)\s|이사장(?:은|이)\s")
# Generic announcement verbs count only when the agency or the city is the speaker.
_PR_VERB = re.compile(r"밝혔다|실시한다|추진한다|나선다|운영한다|개최한다|선정됐|수상|업무\s*협약|MOU|캠페인|보도\s*자료|"
                      r"최소화|만전|최선을\s*다|(?:한다|했다|된다)고\s*(?:밝혔|전했|설명했)")
_SPEAKER = re.compile(r"서울\s*시설\s*공단|(?<![가-힣])공단|서울시(?!의회)|시의회|의원|구청장|(?<![가-힣])시장(?![가-힣])")
# Headlines of announcements and drills: they mention the hazards they prevent or detect.
_ANNOUNCE = re.compile(r"점검|대비|예방|감지|진단|도입|간소화|추진|총력|훈련|개통|완료|확대|강화|선정|개최|실시|나선다|"
                       r"구축|신고하면|포상|앞당|손질|유예|규제\s*철폐|수범\s*사례|안전\s*조치|살핀다|지킨다|캠페인|입찰|낙찰|동향|"
                       r"대청소|단속|무단\s*투기|정상\s*운영|무료\s*개방|예산|계획|신설|지하화|공약|약속|협의|발의|조례|"
                       r"안내|신청|이용\s*방법|가이드|플랫폼|챗봇|(?<![A-Za-z])AI|인공지능|회차|최고점|평가|대책|가동")
# Police case reports, traffic bulletins and tender digests are facts whoever publishes them.
_BULLETIN = re.compile(r"수범\s*사례|안전\s*조치|교통\s*(?:상황|정보)|입\s*낙찰|입찰|낙찰|신고하면|포상")
# An announcement of repair or replacement mentions the defect it fixes.
_PR_ACTION = re.compile(r"교체|개선|정비|보수|설치|도입|예방|해소|확충|강화|시범|훈련")
_TRAFFIC = re.compile(r"교통\s*(?:정보|상황)|정체|서행|지체|밀리|소통|통제|추돌|사고|귀성|귀경|출근길|퇴근길|"
                      r"우회|개통|차로|차선|공사|점검|휴관|휴장|운영\s*시간")
# Operating notices in a story body: closures, maintenance, fares, passes, suspensions.
_NOTICE = re.compile(r"통제|점검|정비|대청소|운영|개방|무료|정기권|요금|중지|폐쇄|재개|공지|안내|실시|추진|개선|교체|설치|"
                     r"지원|확대|도입|연장|변경|단속|포상|개통|착공|준공|완공|예정|계획")
_NEAR_ISSUE = 60
# Issue rules that also hold in cafés, and how close to the facility name they must be there.
_CAFE_ISSUES = frozenset({"flood", "defect"})
_CAFE_NEAR = 30
_NEWS_FLOOD_NEAR = 30
# Words around a flood word that make it a precaution, a risk or a plan rather than damage.
_FLOOD_GUARD = re.compile(r"대비|우려|방지|예방|취약|점검|훈련|막아|오명|대응|선제|침수\s*시|위험|상습|경보|주의보|피해\s*없")
_NEAR_FACT = 25


def _reply(relevance, sentiment, reason, quote, polarity="context", excluded=None):
    return {"relevance": relevance, "sentiment": sentiment, "aspect": None, "reason": reason,
            "exclusion_reason": excluded,
            "evidence": [{"quote": quote, "polarity": polarity}] if quote else []}


def _mentions(field, pattern):
    """Spans of genuine references: drop street addresses, station names and other regions."""
    spans = []
    for m in pattern.finditer(field):
        after = field[m.end():m.end() + 12]
        before = field[max(0, m.start() - 10):m.start()]
        if (_ADDRESS.match(after) or _NAME_SUFFIX.match(after) or _REGION_BEFORE.search(before)
                or re.search(r"메가박스\s*$|CGV\s*$", before)):
            continue
        spans.append(m)
    return spans


class _Text:
    """Title and snippet with the facility's references, for literal quoting by field."""

    def __init__(self, post, pattern):
        self.fields = list(dict.fromkeys(f for f in (post.title, post.snippet) if f.strip()))
        self.title = post.title
        self.all = " ".join(self.fields)
        self.found = [(field, m) for field in self.fields for m in _mentions(field, pattern)]

    def find(self, pattern):
        return next((m for field in self.fields if (m := pattern.search(field))), None)

    def near(self, pattern, window):
        """First match within `window` characters of a facility reference in the same field."""
        for field, ref in self.found:
            for m in pattern.finditer(field):
                if m.start() - window <= ref.end() and ref.start() <= m.end() + window:
                    return m
        return None

    def quote(self, text):
        return text if any(text and text in f for f in self.fields) else (self.fields[0][:60] if self.fields else "")


def _flooded(t, window):
    """Water reported on this facility, not a precaution, a plan or a risk statement."""
    for field, ref in t.found:
        for m in _FLOOD_DAMAGE.finditer(field):
            if m.start() - window <= ref.end() and ref.start() <= m.end() + window:
                if _FLOOD_GUARD.search(field[max(0, m.start() - 10):m.end() + 10]):
                    continue
                return m
    return None


def _weather_closure(t, news=True):
    """A flood, snow or ice closure of this facility, unless the story reports its reopening.

    Travel and daily-life posts mention rain and a road far apart; there both must sit by the road."""
    if not news:
        cause = t.near(_WEATHER_CLOSURE, _NEAR_ISSUE)
        return cause.group() if cause and t.near(_CLOSURE, _NEAR_ISSUE) else None
    cause = t.find(_WEATHER_CLOSURE)
    if not cause:
        return None
    closed = t.near(_CLOSURE, _NEAR_ISSUE) or _CLOSURE.search(t.title) or t.near(_WEATHER_CLOSURE, _NEAR_ISSUE)
    if not closed or not (t.near(_WEATHER_CLOSURE, 120) or _WEATHER_CLOSURE.search(t.title)):
        return None
    return closed.group() if closed.re is _WEATHER_CLOSURE else cause.group()


def screen(facility, post, pattern, anchored):
    """Return (decision, mentions); a None decision continues with the clause rules."""
    t = _Text(post, pattern)
    first = t.found[0][1].group() if t.found else None

    def irrelevant(reason, quote, code="other_target"):
        return _reply("irrelevant", None, reason, t.quote(quote), excluded=code), t.found

    def decide(sentiment, reason, quote, polarity):
        return _reply("related", sentiment, reason, t.quote(quote), polarity), t.found

    # 1. Is the managed facility itself referenced?
    if not t.found or not anchored:
        return irrelevant("제목·요약에 대상 시설이 언급되지 않습니다.", t.fields[0][:60] if t.fields else "", "not_mentioned")
    required = _REQUIRED.get(facility.id)
    if required and not required.search(t.all):
        return irrelevant("검색어 일부만 일치하고 해당 사업을 다루지 않습니다.", first, "not_mentioned")
    own_section, foreign_section = _SECTION.get(facility.id, (None, None))
    if foreign_section and (hit := t.find(foreign_section)):
        return irrelevant("공단 관리 구간이 아닌 곳을 다룹니다.", hit.group())
    if (near_foreign := _SECTION_NEAR.get(facility.id)) and (hit := t.near(near_foreign, 20)):
        return irrelevant("공단 관리 구간이 아닌 곳을 다룹니다.", hit.group())
    if own_section and not own_section.search(t.all):
        return irrelevant("공단 관리 구간이 아닌 곳을 다룹니다.", first)
    elsewhere = _OWNED_ELSEWHERE.get(facility.id)
    if elsewhere and (hit := t.find(elsewhere)):
        return irrelevant("다른 등록 시설·사업을 다룹니다.", hit.group())
    if facility.id in _AGENCY_DEFINED and (other := t.find(_OTHER_AGENCY)) and not _AGENCY_SUBJECT.search(t.all):
        return irrelevant("이름이 비슷한 다른 기관을 다룹니다.", other.group())
    if facility.id == "accessible-taxi" and (hit := t.find(_OTHER_REGION_TAXI)
                                             or (_REGION_TITLE.search(t.title) if "서울" not in t.all else None)):
        return irrelevant("다른 지역·업체의 이동 서비스를 다룹니다.", hit.group())

    # 2. Genres that never concern the facility.
    news = post.channel == "news"
    for code, reason, genre in _EARLY:
        if code == "business" and news or code == "job" and _AGENCY_SUBJECT.search(t.all):
            continue
        if hit := t.find(genre):
            return irrelevant(reason, hit.group(), "unrelated_promotion" if code == "business" else "other_target")
    strong, weak = t.find(_ESTATE_STRONG), {m.group() for m in _ESTATE_WEAK.finditer(t.all)}
    if strong or len(weak) >= 2:
        return irrelevant("부동산·입지 홍보 글입니다.", strong.group() if strong else t.find(_ESTATE_WEAK).group(),
                          "unrelated_promotion")
    # Home and venue ads praise road access; for parks and venues "가까워" is a visitor's remark.
    if facility.id in _ROADS and (access := t.near(_ACCESS, 30)):
        return irrelevant("시설은 위치·교통편으로만 언급됩니다.", access.group(), "location_only")

    # 3. Issues: flood damage, criticism, complaints and defects of this facility.
    critic = t.find(_CRITIC)
    critic = critic if critic and not _CRITIC_PRAISE.search(critic.group()) else None
    critic = critic or _CRITIC_TITLE.search(t.title)
    # A headline about a defect or a complaint is not an announcement even if it names a plan.
    critical = _CRITICAL.search(t.title) or t.near(_CRITICAL, _NEAR_ISSUE)
    alarmed = bool(critic or critical or _DEFECT.search(t.title) or _COMPLAINT.search(t.title)
                   or _FLOOD_DAMAGE.search(t.title))
    titled = bool(_SPEAKER.search(t.title) or pattern.search(t.title))
    if (bulletin := _BULLETIN.search(t.title)) and not alarmed:
        return decide("neutral", "교통·운영 상황을 알리는 사실 보도입니다.", bulletin.group(), "context")
    if (announce := _ANNOUNCE.search(t.title)) and titled and not alarmed:
        return decide("neutral", "공단·서울시의 발표·점검·안내입니다.", announce.group(), "context")
    resolved = _RESOLVED.search(t.title) or t.near(_RESOLVED, _NEAR_ISSUE)
    # Report-style issue rules come from news. Cafés repost news and carry drivers' complaints, so
    # some rules apply there within a tighter window; blogs keep only council criticism (the same
    # words describe marathons, property ads and other people's roads).
    cafe = post.channel == "cafe"
    near = _NEAR_ISSUE if news else _CAFE_NEAR

    # A headline about a defect, flood or complaint lets body words such as "저조" count as criticism.
    troubled = bool(_DEFECT.search(t.title) or _COMPLAINT.search(t.title) or _FLOOD_DAMAGE.search(t.title)
                    or _CRITIC_TITLE.search(t.title))

    def on(rule):
        return news or cafe and rule in _CAFE_ISSUES

    if on("flood") and (flood := _flooded(t, near if not news else _NEWS_FLOOD_NEAR)) and not resolved:
        return decide("negative", "시설 침수·범람 피해를 다룹니다.", flood.group(), "negative")
    if critic:
        return decide("negative", "의회·감사·주민이 시설 운영을 지적합니다.", critic.group(), "negative")
    if on("critical") and (critical := (_CRITICAL.search(t.title) if news else None)
                           or (t.near(_CRITICAL, near) if troubled else None)):
        return decide("negative", "시설 운영의 문제·부족을 보도합니다.", critical.group(), "negative")
    if on("complaint") and (complaint := t.near(_COMPLAINT, near)
                            or (t.find(_COMPLAINT) if news and len(t.all) < 160 else None)):
        return decide("negative", "이용자가 겪은 불편·불만을 표현합니다.", complaint.group(), "negative")
    pr = t.find(_PR) or (t.find(_PR_VERB) if _SPEAKER.search(t.all) else None)
    defect = t.near(_DEFECT, near) if on("defect") else None
    maintained = t.near(_MAINTENANCE, _NEAR_ISSUE) or _MAINTENANCE.search(t.title)
    if defect and not maintained and not (pr and t.find(_PR_ACTION)):
        return decide("negative", "시설물 결함·고장·관리 문제를 다룹니다.", defect.group(), "negative")

    # 4. Facts: rain or snow closures, announcements, operating notices next to the facility.
    if closure := _weather_closure(t, news):
        return decide("neutral", "기상에 따른 통제·교통 상황을 전달합니다.", closure, "context")
    if pr:
        return decide("neutral", "공단·서울시의 공식 발표나 홍보입니다.", pr.group(), "context")
    if defect:
        return decide("neutral", "시설 점검·정비·단속을 알립니다.", (maintained or defect).group(), "context")
    if news and (notice := t.near(_NOTICE, 30)):
        return decide("neutral", "시설 운영에 관한 사실을 전달합니다.", notice.group(), "context")

    # 5. Genres that a venue report can share; a review of the venue's amenities survives.
    from .local import _TONE, stated

    venue_use = bool(t.near(_AMENITY, 30))
    # A visitor's own verdict next to the facility name outweighs the genre of the post.
    from .local import _reviewed
    reviewed = not news and any(_reviewed(facility, field) for field in t.fields)
    # Inside a game or concert post only a rated venue attribute (seats, view, toilets) counts.
    attribute_review = not news and any(_reviewed(facility, field, attribute_only=True) for field in t.fields)
    for field, m in t.found:
        after = field[m.end():m.end() + 30]
        if _EVENT_AT.match(after) and not venue_use and not _DRILL.search(after):
            return irrelevant("시설은 행사 장소로만 등장합니다.", field[m.start():m.end() + 8].strip())
    for code, reason, genre in _LATE:
        # A visit report titled with the facility is about the facility.
        if code in ("listicle", "overseas") and news:
            continue
        if code == "event" and attribute_review:
            continue
        if code == "travel" and (news or pattern.search(t.title)) or (reviewed and code in ("travel", "crime", "car")):
            continue
        hit = genre.search(t.title) if code == "listicle" else t.find(genre)
        if hit and not (code == "event" and venue_use):
            return irrelevant(reason, hit.group())
    return None, t.found


def traffic_fact(post, pattern):
    """A traffic or operating fact stated next to a reference to the facility.

    Blogs and cafés mention congestion in passing; there the headline must be about the road."""
    t = _Text(post, pattern)
    fact = t.near(_TRAFFIC, _NEAR_FACT)
    if fact and post.channel != "news" and not (pattern.search(t.title) or _TRAFFIC.search(t.title)):
        return None
    return fact
