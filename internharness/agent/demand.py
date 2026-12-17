"""Build a deterministic, quote-grounded demand index from a verified public snapshot."""

from collections import Counter
from hashlib import sha256
import re
from urllib.parse import urlsplit

from ..tags import MAX_DESCRIPTION_CHARS

# These are the exact v1 labels produced by classifiers.role.
FAMILIES = {"swe": "CS", "data": "Data", "ai_ml": "AI/ML"}
VOCABULARIES = {
    "swe": ("python", "java", "cpp", "javascript", "typescript", "sql", "git",
            "react", "rest_api", "docker", "linux", "testing"),
    "data": ("sql", "python", "excel", "r", "tableau", "power_bi", "pandas",
             "spark", "dbt", "statistics"),
    "ai_ml": ("python", "pytorch", "tensorflow", "jax", "scikit_learn", "sql",
              "cpp", "cuda", "huggingface", "docker"),
}

# Shared canonical vocabulary used for requirement extraction, matching, and story tagging.
# Ordered so longer/more-specific aliases precede shorter prefixes (e.g. cpp/csharp before c).
SHARED_VOCABULARY = (
    "python",
    "javascript",
    "typescript",
    "java",
    "cpp",
    "csharp",
    "c",
    "go",
    "rust",
    "r",
    "sql",
    "bash",
    "html_css",
    "matlab",
    "git",
    "react",
    "rest_api",
    "docker",
    "kubernetes",
    "linux",
    "testing",
    "aws",
    "gcp",
    "azure",
    "cloud",
    "databases",
    "excel",
    "ms_office",
    "tableau",
    "power_bi",
    "pandas",
    "spark",
    "dbt",
    "data_pipelines",
    "data_visualization",
    "data_analysis",
    "statistics",
    "data_structures_algorithms",
    "machine_learning",
    "deep_learning",
    "llms",
    "computer_vision",
    "nlp",
    "pytorch",
    "tensorflow",
    "jax",
    "scikit_learn",
    "cuda",
    "huggingface",
    "operating_systems",
    "embedded",
    "networking",
    "security",
    "ros",
    "distributed_systems",
)

ALIASES = {
    "python": r"python(?:\s*3(?:\.\d+)?)?",
    "cpp": r"c\+\+|cpp",
    "csharp": r"c#|c[- ]sharp",
    "c": r"(?-i:C)(?![+#])",
    "go": r"golang|(?-i:Go)(?!\s*(?:to|through|beyond|above|into|out|back|on|up|down|from|over|around|ahead|forward|fast|far|deep|further|wrong|well|together|viral|live|public|global|green|digital|-to-market|-between)\b)",
    "rust": r"(?-i:Rust)|rust(?=\s+(?:programming|language|development|code|experience|skills?|proficiency))",
    "javascript": r"javascript|node\.js|nodejs|(?-i:JS)",
    "typescript": r"typescript|(?-i:TS)",
    "bash": r"bash|shell\s+script(?:ing|s)?|powershell",
    "html_css": r"html5?|css3?",
    "matlab": r"matlab|simulink",
    "git": r"git(?:hub|lab)?",
    "react": r"react(?:\.js|js)?(?!\s+(?:to|quickly|effectively)\b)",
    "rest_api": r"rest(?:ful)?[ -]+(?:apis?|web services?)|graphql|grpc|web\s+apis?|(?-i:APIs?)",
    "kubernetes": r"kubernetes|(?-i:K8s)|k8s",
    "linux": r"linux|unix",
    "testing": r"(?:unit|integration|automated|software|end-to-end) tests?|testing",
    "aws": r"amazon\s+web\s+services|(?-i:AWS)",
    "gcp": r"google\s+cloud(?:\s+platform)?|(?-i:GCP)",
    "azure": r"(?:microsoft\s+)?azure",
    "cloud": r"cloud(?:[- ]based)?\s+(?:platforms?|computing|infrastructure|services?|architectures?|environments?|technologies?|providers?|native|deployments?|systems?|development)|public\s+cloud",
    "databases": r"(?:relational\s+|nosql\s+|sql\s+)?databases?(?!\s+using\s+sql\b)|nosql|postgresql|postgres|mysql|mongodb|redis|dynamodb",
    "excel": r"microsoft\s+excel|ms\s+excel|(?-i:Excel)(?!\s+(?:at|in)\b)",
    "ms_office": r"microsoft\s+office|ms\s+office|office\s+(?:suite|365)|powerpoint|microsoft\s+word|ms\s+word|(?<=\bExcel,\s)(?-i:Word)|(?<=\bPowerPoint,\s)(?-i:Word)|google\s+(?:sheets|slides|workspace)",
    "r": r"(?-i:R)(?!\s*(?:&|[-–])\s*[a-z])",
    "power_bi": r"power\s*bi",
    "spark": r"apache\s+spark|pyspark|(?-i:Spark)(?!\s+(?:program|foundation|initiative|award|team|community|your|a|the)\b)",
    "data_pipelines": r"data\s+pipelines?|data\s+warehous(?:e|es|ing)|data\s+modeling|(?-i:ETL)\b|airflow",
    "data_visualization": r"data\s+visuali[sz]ations?|visuali[sz]ation\s+tools?|looker|matplotlib|seaborn|plotly|(?-i:BI)\s+tools?",
    "data_analysis": r"data\s+analy(?:sis|tics)|exploratory\s+data\s+analysis|quantitative\s+analysis|analyze\s+data",
    "statistics": r"statistics|statistical\s+(?:analysis|modeling|modelling|methods?|inference)",
    "data_structures_algorithms": r"(?<!scientific\s)data\s+structures?(?:\s+(?:and|&)\s+algorithms?)?|(?<!learning\s)(?<!ml\s)algorithms?(?:\s+(?:and|&)\s+data\s+structures?)?|(?-i:DSA)",
    "machine_learning": r"machine[- ]learning|(?-i:ML)(?=\s+(?:models?|frameworks?|pipelines?|systems?|algorithms?|engineering|engineers?|research|tools?|libraries|workflows?|techniques?|concepts?|fundamentals|experience|skills?|projects?|methods?|background)|[,/)])|(?<=\bAI/)(?-i:ML)",
    "deep_learning": r"deep[- ]learning|neural\s+networks?|(?-i:DL)\s+(?:models?|frameworks?|techniques?|systems?)",
    "llms": r"large\s+language\s+models?|(?-i:LLMs?)|generative\s+ai|gen\s*ai|ai\s+agents?|agentic\s+ai|prompt\s+engineering|retrieval[- ]augmented\s+generation|(?-i:RAG)\b|language\s+modeling|ai\s+coding\s+tools",
    "computer_vision": r"computer\s+vision|(?-i:OpenCV)|image\s+(?:processing|recognition|classif(?:ication|ier)|segmentation)|object\s+detection|3d\s+vision",
    "nlp": r"natural\s+language\s+processing|(?-i:NLP)",
    "scikit_learn": r"scikit[- ]learn|sklearn",
    "huggingface": r"hugging\s*face",
    "operating_systems": r"operating[- ]systems?|(?-i:RTOS)|(?-i:OS)\s+(?:concepts?|fundamentals?|internals?|kernels?|development)",
    "embedded": r"embedded\s+(?:systems?|software|firmware|programming|development|linux|devices?|hardware|communication)|firmware|microcontrollers?|microprocessors?|(?-i:FPGA|ASIC|UART|SPI|I2C)",
    "networking": r"computer\s+networks?|networking(?:\s+(?:fundamentals?|protocols?|concepts?|skills?|technologies?|architecture|layers?|systems?|experience|knowledge))|network\s+(?:protocols?|engineering|architecture|fundamentals?|layers?|programming)|tcp\s*/?\s*ip|ethernet|wi-?fi|bluetooth|(?-i:DNS|HTTP|HTTPS|BGP|VLAN|VoIP)",
    "security": r"cyber\s*security|information\s+security|infosec|application\s+security|network\s+security|data\s+security|cryptography|incident\s+response|penetration\s+testing|vulnerability\s+(?:assessment|management|scanning)|security\s+(?:fundamentals?|basics?|engineering|operations?|architecture|protocols?|controls?|principles?|concepts?)",
    "ros": r"robot\s+operating\s+system|(?-i:ROS\s*2?)",
    "distributed_systems": r"distributed\s+systems?(?:\s+design)?|microservices?|kafka|high[- ]performance\s+computing|(?-i:HPC)",
}


def _compile_skills(skills):
    return re.compile(
        r"(?<!\w)(?:" + "|".join(f"(?P<{skill}>{ALIASES.get(skill, skill)})" for skill in skills)
        + r")(?!\w)", re.I,
    )


SKILLS = {family: _compile_skills(skills) for family, skills in VOCABULARIES.items()}
SHARED_SKILLS = _compile_skills(SHARED_VOCABULARY)
ALL_SKILLS = frozenset(SHARED_VOCABULARY)

# Headings may be standalone lines or introduce text on the same line.
SECTION_TOPICS = r"education|qualifications?|requirements?|skills?(?:sets?)?|experiences?|knowledge|competencies|criteria|abilities"
SECTION_LIST = (
    rf"(?:{SECTION_TOPICS})(?:\s*(?:,\s*(?:and\s+)?|/|&|\s+(?:and|&|/)\s+)\s*(?:{SECTION_TOPICS}))*"
)
MUST_HAVES = r"must[- ]haves?"
CORE_HEADING = re.compile(
    rf"(?:(?:basic|minimum|core|key|required|essential|mandatory|technical|candidate|your|position|job|role|program) )*"
    rf"(?:{SECTION_LIST}|qual requirements)(?: required| for (?:this|the) (?:position|role))?"
    rf"(?:\s*\((?:{MUST_HAVES}|required|{SECTION_LIST})\))?"
    r"|(?:what|who) we(?:['’]re| are) looking for|who are we looking for"
    r"|what we (?:look for(?: in (?:a|our ideal) candidate)?|want from you|expect (?:from|of) you)"
    r"|what you(?: will|['’]ll)? (?:bring|need|(?:already )?have)"
    r"(?: (?:to the (?:table|team)|to succeed|to be successful|in this role|to [\w ]+))?"
    r"|what makes you a (?:good|great|strong) fit"
    r"|you(?:(?: might| would| could)(?: be)?|['’]d be| are|['’]re) a"
    r"(?: good| great| strong)? fit,? if(?: you(?: have)?)?"
    rf"|who you are|about you|your (?:background|profile|(?:present|current) skillset)"
    rf"|track[- ]specific skills|(?:(?:the|our) )?ideal candidates?|you(?: have)?|required|essentials|{MUST_HAVES}"
    r"|experience that matters most", re.I,
)
OPTIONAL_CUE = (
    r"preferred|desirable|nice[- ]to[- ]haves?|helpful(?: to have)?|"
    r"bonus(?: points)?(?: if you have)?|optional"
)
PREFERRED_HEADING = re.compile(
    rf"(?:(?:education and )?(?:{OPTIONAL_CUE}|desired|additional|ideal|pluses|accelerators)\b"
    rf"(?:\s*(?:/\s*(?:good|nice)[- ]to[- ]haves?|\s+(?:{SECTION_LIST}|to have)))?"
    r"|advantage(?:s)?(?:\s*[-–—]?\s*(?:experience with the following|skills|qualifications))?"
    r"|(?:it(?: is|['’]s)|(?:it would|it['’]d) be) (?:nice|great|impressive) if(?: you(?: have(?: one or more of these)?)?)?"
    r"|nice if you have|we prefer|bonus points for"
    r"|(?:what sets you apart|how you can stand out|what would make you stand out)"
    r"|experience that(?: is|['’]s) (?:nice|great) to have"
    r"|(?:these skills|it) would be (?:amazing|a plus)|good to have)"
    r"(?:\s*\((?:optional|not required|nice[- ]to[- ]haves?|a plus)\)|,?\s+but not required)?", re.I,
)
OTHER_HEADING = re.compile(
    r"(?:[\w ]*\b(?:responsibilities|duties|benefits|perks|compensation|salary|pay range|leadership competencies)"
    r"(?: and [\w ]+)?|(?:base |hourly )?(?:salary|pay) range|what you(?: will|['’]ll) (?:actually )?"
    r"(?:do(?: at .+)?|be doing|be working on|be responsible for|learn(?: and achieve)?|gain|get(?: to work on)?|"
    r"work on|leave with|look forward to(?: at .+)?)"
    r"|(?:your )?day[- ]to[- ]day|in this role|a day in the life|what to expect"
    r"|what we (?:offer|do|can offer you)|(?:more )?about (?:us|the role|the (?:company|team|position)|this role|our program|[A-Z][\w.&-]+(?: [A-Z][\w.&-]+){0,3})|you will|what you(?: will|[\'’]ll) be building"
    r"|(?:role|job|position) (?:description|overview|summary)|overview|"
    r"[-\w ]+ (?:overview|description)|"
    r"how (?:you(?: will|['’]ll) (?:make an impact|contribute)|to apply)"
    r"|(?:the )?impact you(?: will|['’]ll) (?:have|make)|the job|who we are"
    r"|(?:your )?day[- ]to[- ]day will include|(?:our |the )?(?:tech stack|technology|"
    r"(?:interview|hiring|application|recruitment) process)|the process|interviewing"
    r"|examples of (?:the )?(?:work|projects) you (?:may|will|might) work on(?: include)?"
    r"|equal opportunity(?: employer)?|(?:additional|other) information|"
    r"our commitment to (?:diversity|inclusion)(?: and inclusion)?|"
    r"life at .+|why (?:join|work with|work at) .+|why you(?: will|['’]ll) love it here"
    r"|what['’]?s in it for you|key functions"
    r"|(?:primary )?location|logistics|compliance)", re.I,
)
HEADINGS = ((PREFERRED_HEADING, "preferred"), (CORE_HEADING, "core"), (OTHER_HEADING, "other"))
BULLET = re.compile(r"^\s*(?:[•▪◦‣●○∙·►・※]\s*|[-*+–—]\s+|\d+\.\s+|\d+\)\s*)")
INLINE_BULLET = re.compile(r"(?<=\S)[ \t]*[•▪◦‣●○∙►・][ \t]*")
HEADING_SEPARATOR = re.compile(r"[:：]|\s+[—–|]\s+")
HEADING_MARKS = " \t#*_\u200b\u200e\u200f\ufeff"
LEADING_DECOR = re.compile(r"^[^\w#]+")
CLAUSE_BOUNDARY = re.compile(
    r"(?<!\bfollowing)(?<!\blanguages)(?<!\btools)(?<!\bskills);\s*"
    r"|(?<!\b[A-Z]\.)(?<!\b[eE]\.g\.)(?<!\b[iI]\.e\.)(?<=[.!?])\s+(?=[A-Z])",
)
MODAL_BREAK = re.compile(r"(?:,\s+(?:(?:and|but)\s+)?|\s+(?:and|but)\s+)(?:with\s+)?", re.I)
QUALIFIER = re.compile(
    r"^(?:(?:requires?|(?:this|the) (?:role|job|position) requires|we require|"
    r"(?:you|candidates|applicants) (?:must(?: have)?|(?:should|need to) have)|"
    r"must (?:have|demonstrate|know|be (?:proficient|familiar|fluent|skilled) (?:in|with|using)))\s+"
    r"|(?:you (?:have|bring) |have )?(?:an? )?(?:minimum(?: of)?\s+)?"
    r"(?:[\d+–-]+\s+(?:years?|months?)(?:\s+of)?\s+)?"
    r"(?:(?:(?:some|prior|hands-on|practical|professional|working|demonstrated|proven|"
    r"basic|foundational|good|deep|strong|solid|intermediate|advanced|relevant|applied|"
    r"programming|coding|scripting|technical|analytical) )*"
    r"(?:experience|knowledge|proficiency|fluency|familiarity|competence|expertise|skills?|exposure|coursework)"
    r"(?:\s+(?:or\s+(?:coursework|project\s+experience|applied\s+experience|experience|knowledge|working\s+knowledge|familiarity)))?"
    r"(?:\s+\w+ly)?\s+(?:working\s+|building\s+|using\s+)?"
    r"(?:with|in|of|to|using|writing|building|developing|programming|training|implementing)\b"
    r"|(?:demonstrated )?(?:ability|ability and willingness) to\b)"
    r"|(?:(?:a )?(?:strong|solid|basic|foundational|working|practical|good|deep|advanced) )?"
    r"(?:understanding|command|background|foundations?|level\s+programming\s+ability) (?:of|in|using)\b"
    r"|(?:proficient|fluent|familiar|skilled|comfortable|expert) (?:in|with|using)\b"
    r"|you (?:are familiar with|understand|can write|have already shipped)\b)", re.I,
)
STRONG_SKILL = re.compile(
    r"^(?:you have |have )?(?:a )?(?:strong|solid|basic|foundational|proficient|working|practical|good)\s+", re.I,
)
SKILL_NOUN = re.compile(
    r"^(?:[\w/+-]+ ){0,7}(?:programming|coding|scripting|usage|skills?|knowledge|experience|proficiency|foundations?|background)\b", re.I,
)
REQUIRED = re.compile(
    r"\b(?:(?<!as )required|mandatory|must[- ]have|(?:is|are) a (?:must|requirement))\b", re.I,
)
REQUIRED_END = re.compile(
    r"\b(?:(?<!as )required|mandatory|(?:is|are) a (?:must|requirement))"
    r"[\s.!?)]*$", re.I,
)
PREFERRED = re.compile(
    rf"\b(?:{OPTIONAL_CUE}|desired|prefer|preferably|preferr?able|or\s+interest\s+in|"
    r"a (?:big |strong |definite |major )?plus|an? (?:added |distinct )?advantage|may vary by team|may include|or\s+(?:a\s+)?(?:strong\s+)?(?:desire|willingness|eagerness)\s+to\s+learn|interest\s+or\s+experience)\b", re.I,
)
NOT_REQUIRED = re.compile(r"\bnot (?:strictly )?(?:required|mandatory|necessary)\b", re.I)
NO_REQUIREMENT = re.compile(r"^(?:there (?:is|are) )?no\b.*\b(?:required|needed|necessary|mandatory)\b", re.I)
NEGATED = re.compile(
    r"\b(?:not\b|(?:do|does)n['’]t\b|without\b|no\s+(?:prior |previous )?"
    r"(?:experience|knowledge|proficiency|familiarity|programming|coding|"
    r"requirements?|need|[\w+]+\s+(?:experience|knowledge)))", re.I,
)
SOFT_INTEREST = re.compile(
    r"^(?:(?:an?\s+)?(?:demonstrated\s+|strong\s+|genuine\s+|keen\s+)?(?:interest|curiosity|passion|enthusiasm|desire|willingness)\s+(?:in|for|about|to)\b|"
    r"(?:eager|excited|willing|passionate)\s+(?:to|about)\b)", re.I,
)
DEGREE_ONLY_CLAUSE = re.compile(
    r"\b(?:pursuing|enrolled\s+in|studying(?:\s*\(or\s+have\s+studied\))?|majoring\s+in|"
    r"working\s+towards?|continuing\s+college|accredited\s+(?:institution|university|college)|"
    r"bachelor['’]?s|master['’]?s|ph\.?d\.?|(?:undergraduate|graduate|university|college)\s+degree|engineering\s+school|degree\s+program|"
    r"stem\s+discipline)\b", re.I,
)
EXPLICIT_SKILL_BRIDGE = re.compile(
    r"\b(?:experience|proficiency|familiarity|knowledge|skills?|coursework|research)\s+(?:in|with|using)\b", re.I,
)
DUTY = re.compile(
    r"^(?:you(?: will|['’]ll| would)\b|we (?:provide|offer|use|work|build)\b|"
    r"(?:our|the) (?:team|company|internship|program) (?:uses?|offers?|provides?|builds?|works?)\b|"
    r"(?:our|the)\s+[\w&/-]+\s+(?:team|group|department|org)\s+(?:is|are)\s+responsible\s+for\b|"
    r"(?:gain|receive|develop|build) (?:hands-on |practical )?(?:experience|skills)\b|"
    r"(?:an? )?(?:opportunity|chance) to\b|"
    r"(?:our |the )?(?:team|company) (?:has|have)\b|"
    r"(?:(?:we|this role|(?:our |the )?(?:interns?|teams?|engineers?)) (?:will |would )?)?"
    r"(?:build|develop|use|work|design|create|maintain|implement|support|manage|"
    r"collaborate|contribute|assist|help|learn|gain)s?\b|"
    r"(?:(?:we|this role|(?:our |the )?(?:interns?|teams?|engineers?)) (?:will |would )?)?write\b|"
    r"responsible for\b)", re.I,
)
NON_SKILL_TESTING = re.compile(r"\b(?:drug|background|screening|medical|substance)\s+(?:tests?|testing)\b", re.I)
NON_SKILL_NETWORKING = re.compile(
    r"\bnetworking\s+(?:events?|opportunities|sessions?|with\b|skills?\s+to\s+build)\b", re.I,
)
R_PREFIX = re.compile(
    r"(?:^|[,/:(]|\b(?:in|with|of|using|either|or|and|and/or|including|such as|one of|like|"
    r"(?:programming )?languages?|required:|preferred:|skills:)\s*)[(*\s]*$", re.I,
)
R_SUFFIX = re.compile(
    r"^\s*(?:$|[.!?]+$|[,/()]|\b(?:or|and|and/or|programming|language|"
    r"experience|proficiency|skills?|(?:is )?(?:required|preferred|mandatory|a plus)|"
    r"for (?:data|analysis|statistics|research|modelling|modeling))\b)", re.I,
)
C_PREFIX = re.compile(
    r"(?:^|[,/:(]|\b(?:in|with|of|using|either|or|and|and/or|including|such as|one of|like|"
    r"(?:programming )?languages?|embedded|required:|preferred:|skills:)\s*)[(*\s]*$", re.I,
)
C_SUFFIX = re.compile(
    r"^\s*(?:$|[.!?]+$|[,/()]|\b(?:or|and|and/or|programming|language|code|development|"
    r"experience|proficiency|knowledge|skills?|is|are|required|preferred|mandatory|for)\b)", re.I,
)
C_FORBIDDEN_BEFORE = re.compile(
    r"\b(?:grade|class|section|schedule|part|option|plan|track|tier|level|type|usb|objective|vitamin|ctrl|series)\s*[-–]?\s*$",
    re.I,
)
C_FORBIDDEN_AFTER = re.compile(r"^\s*(?:[-–]\s*(?:suite|level)|corp(?:oration)?)\b", re.I)
GO_PREFIX = re.compile(
    r"(?:^|[,/:(]|\b(?:in|with|of|using|either|or|and|and/or|including|such as|one of|like|a|an|"
    r"(?:programming )?languages?|required:|preferred:|skills:)\s*)[(*\s]*$", re.I,
)
GO_SUFFIX = re.compile(
    r"^\s*(?:$|[.!?]+$|[,/()]|\b(?:or|and|and/or|programming|language|development|code|"
    r"microservices?|services?|servers?|backend|cli|apps?|applications?|apis?|tools?|libraries|projects?|"
    r"experience|proficiency|knowledge|skills?|is|are|required|preferred|mandatory|a plus)\b)", re.I,
)
ML_FORBIDDEN_BEFORE = re.compile(r"\d\s*$")

CHOICE_SEPARATOR = re.compile(r"\s*[,/]?\s+\b(?:and/or|or)\b\s+", re.I)
EXPLICIT_CHOICE = re.compile(r"\b(?:at least\s+)?one\s+of\b(?:\s+the\s+following\b)?\s*[:;]?\s*", re.I)
EXPLICIT_SEPARATOR = re.compile(r"\s*,\s*(?:(?:and/or|or|and)\s+)?|\s+(?:and/or|or|and)\s+", re.I)
OR_BOTH = re.compile(r",\s*or\s+both\b", re.I)
TRAILING_CONTEXT = re.compile(
    r"(?:\s+(?:gained|acquired|obtained|developed)\s+(?:through|from|in)\b.*|"
    r",\s*with\s+(?:practical\s+|hands-on\s+)?experience\b.*|"
    r"\s+to\s+(?:organize|conduct|build|create|analyze|develop|implement|solve|write)\b.*|"
    r"\s*\((?:academic|project|self-taught)[^()]*\))$",
    re.I,
)
COUNTED_EXAMPLES = re.compile(
    r"(?:\b(?:at least\s+one|one\s+or\s+more|some\s+of\s+the\s+following|any\s+of\s+the\s+following|one|any|an?)\s+(?!of\b)[\w-]+(?:\s+[\w-]+)*"
    r"(?:\s*\((?P<parenthetical>[^()]+)\)|(?:\s*,\s*|\s+)(?:such\s+as|like|including)\s+(?P<examples>[^()]+)|[:;]\s*(?P<colon>[^()]+))"
    r"|\b(?:programming|scripting|query|processing|visualization|analytics|testing|cloud|ml|ai|ai/ml|dl|deep\s+learning|modern|embedded|communication|microsoft\s+office|office)?\s*"
    r"(?:languages?|frameworks?|tools?|libraries|platforms?|databases?|technologies|systems?|environments?|interfaces?|protocols?)"
    r"(?:\s*,\s*|\s+)(?:such\s+as|like|including)\s+(?P<plural_examples>[^()]+))"
    r"\s*[.!?]*$", re.I,
)
EXAMPLE_TAIL = re.compile(
    r"(?:,\s*|\s+)(?:etc\.?|or\s+(?:similar|equivalent|comparable|related|other|another)\b.*|and\s+the\s+like)$",
    re.I,
)
OPEN_CHOICE_TAIL = re.compile(
    r"^(?:(?:a\s+)?(?:similar|equivalent|comparable|related|other|another)\b.*|etc\.?|the\s+like)$",
    re.I,
)
EXAMPLE_INTRO = r"\s*(?:e\.g\.|for example\b|such as\b|like\b|including\b)\s*[:,]?\s*"
PARENTHETICAL = re.compile(r"\s*\(([^()]+)\)\s*[.!?]*$")
ILLUSTRATION = re.compile(rf"\s*\({EXAMPLE_INTRO}(?P<examples>[^()]+)\)", re.I)
BEFORE_CHOICE = re.compile(r"(?:,\s*(?:and\s+)?|\s+and\s+)$", re.I)
CHOICE_JOIN = re.compile(r",\s*(?:(?:and|plus|as well as)\s+)?|\s+(?:and|plus|as well as)\s+", re.I)
EITHER = re.compile(r"\beither\b", re.I)
AFTER_CHOICE = re.compile(r",\s*(?:plus|as well as)\s+", re.I)
AFTER_EXAMPLE_CHOICE = re.compile(
    r",\s*and\s+(?=(?:(?:basic|strong|solid|some|working)\s+)?([^,]+?)\s*[.!?]*$)", re.I,
)
SLASH_CHOICE = re.compile(r"(?<=[\w+])\s*/\s*(?=\w)")
CHOICE_SUFFIX = re.compile(
    r"^\s*(?:[.!?)]|$|[-–—]\s*required\b|(?:experience|proficiency|knowledge|familiarity|skills?|"
    r"programming|language|code|development|environments?|"
    r"for|to|in|is|are|required|preferred|(?:a )?plus)\b)", re.I,
)
CHOICE_PREFIX = re.compile(
    r"^(?:(?:(?:experience|knowledge|familiarity|proficiency)\s+(?:in|with|of)|"
    r"(?:working|programming)\s+(?:in|with)|(?:in|with|using|particularly\s+with)|(?:at least )?one of|"
    r"either)\s+)*[(*\s]*$", re.I,
)

# A small local lexical filter. Unknown prose is reported separately from identified
# non-English prose. Skill names and company names are poor language signals.
WORDS = re.compile(r"[^\W\d_]+")
ENGLISH = frozenset((
    "a an and applicants are as at be basic benefits bring by candidate candidates company "
    "degree desired education essential experience familiarity for from graduate has have "
    "internship is it join knowledge learn looking minimum must need of on one or our "
    "preferred proficiency qualifications qualification required requirements requirement "
    "responsibilities role skills strong team that the their this to use we what who will "
    "with work working would years you your"
).split())
OTHER_LANGUAGE_LEXICONS = (
    ("spanish", frozenset(
        "años buscamos conocimientos con del desarrollar el en es experiencia las los manejo o para "
        "puesto requisitos requeridos se sus una un uso habilidades prácticas y".split()
    )),
    ("french", frozenset(
        "avec compétences connaissances dans de des du en et expérience les maîtrise ou pour poste "
        "qualifications requis requise souhaitée sur une vous votre".split()
    )),
    ("german", frozenset(
        "anforderungen auf aus bei das dem den der die durch du ein eine erfahrung fähigkeiten für gute "
        "kenntnisse mit oder sein sind sowie über und von voraussetzungen wir".split()
    )),
    ("portuguese", frozenset(
        "anos com conhecimentos das dos em experiência habilidades ou para pelo práticas requisitos "
        "sobre suas uma você".split()
    )),
    ("italian", frozenset(
        "anni con conoscenza dei della delle esperienza gli la nel nella per più requisiti sul una".split()
    )),
    ("dutch", frozenset(
        "aan bij deze een ervaring het kennis met opleiding of onze vaardigheden voor wordt".split()
    )),
    ("polish", frozenset(
        "do doświadczenie jest lub nas od oraz pracy wymagania znajomość".split()
    )),
    ("turkish", frozenset(
        "bir deneyim eşit için ile nitelikler olan sahibi veya yıllık".split()
    )),
)
OTHER_LANGUAGES = tuple(lex for _, lex in OTHER_LANGUAGE_LEXICONS)
NON_LATIN = re.compile(r"[\u0370-\u052f\u0590-\u08ff\u0900-\u109f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def safe_url(value: str) -> str:
    """Return an absolute HTTP(S) posting URL or an empty string."""
    if not isinstance(value, str) or any(ord(char) < 33 or char.isspace() for char in value):
        return ""
    try:
        parts = urlsplit(value)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return value
    except ValueError:
        pass
    return ""


def detect_non_english_language(text: str) -> str | None:
    """Return the detected non-English language name if prose is clearly non-English."""
    words = WORDS.findall(text[:4_000].casefold())
    letters = sum(map(len, words))
    if not letters:
        return None
    if len(NON_LATIN.findall("".join(words))) * 3 > letters:
        return "non_english"
    unique = set(words)
    english = len(unique & ENGLISH)
    best_lang, best_count = None, 0
    for lang, lexicon in OTHER_LANGUAGE_LEXICONS:
        count = len(unique & lexicon)
        if count > best_count:
            best_lang, best_count = lang, count
    if best_count >= 2 and best_count > english:
        return best_lang
    return None


def _language(text: str) -> str:
    words = WORDS.findall(text[:4_000].casefold())
    letters = sum(map(len, words))
    if not letters:
        return "unknown"
    if len(NON_LATIN.findall("".join(words))) * 3 > letters:
        return "non_english"
    unique = set(words)
    english = len(unique & ENGLISH)
    other = max(len(unique & lexicon) for lexicon in OTHER_LANGUAGES)
    if other >= 2 and other > english:
        return "non_english"
    return "english" if english else "unknown"


def _heading(line: str) -> tuple[str, str, str] | None:
    # Markdown decorations and leading symbols/emoji are recognized without altering quotes.
    is_md = bool(re.match(r"^#{1,6}\s", line))
    cleaned = line if is_md else LEADING_DECOR.sub("", line)
    separator = HEADING_SEPARATOR.search(cleaned)
    name = cleaned[:separator.start()] if separator else cleaned
    rest = cleaned[separator.end():] if separator else ""
    name = " ".join(name.strip(HEADING_MARKS).rstrip(".…!?").split())
    for pattern, kind in HEADINGS:
        if pattern.fullmatch(name):
            if cleaned.startswith(("**", "__")) and rest.startswith(cleaned[:2]):
                rest = rest[2:]
            return kind, name, rest.strip()
    if is_md:
        return "", name, rest.strip()
    return None


def _choice_list_intro(line: str) -> bool:
    choice = EXPLICIT_CHOICE.search(line)
    return choice is not None and not line[choice.end():].strip()


def _line_spans(text: str):
    """Keep wrapped lists and explicit choice blocks in their original wording."""
    pending = ""
    for line in text.splitlines(keepends=True):
        initial = line.strip()
        bullet = BULLET.match(initial)
        nested = len(line) - len(line.lstrip()) > len(pending) - len(pending.lstrip())
        choice_arm = bullet and _choice_list_intro(pending.partition("\n")[0]) and (
            not BULLET.match(pending) or nested
        )
        continuation = initial and not bullet and (
            pending.rstrip().endswith((",", " or", " and/or")) or initial.lower().startswith("or ")
        ) and _heading(initial) is None
        if choice_arm or continuation:
            pending += line
        else:
            if pending.strip():
                yield pending.strip()
            pending = line
    if pending.strip():
        yield pending.strip()


def _split_modal_clauses(clause: str, skills: re.Pattern):
    """Split independently qualified clauses such as 'SQL required, Python is a plus'."""
    start = 0
    for delimiter in MODAL_BREAK.finditer(clause):
        left = clause[start:delimiter.start()].strip()
        right = clause[delimiter.end():].strip()
        if not left or not right:
            continue
        left_has_kind = REQUIRED.search(left) or PREFERRED.search(left) or NEGATED.search(left)
        right_has_kind = REQUIRED.search(right) or PREFERRED.search(right) or NEGATED.search(right)
        qualifier = QUALIFIER.match(right)
        contrast = delimiter.group().strip().lower().endswith(("with", "but"))
        independent = contrast or PREFERRED.match(right) or NO_REQUIREMENT.match(right)
        different_modes = right_has_kind and (
            left_has_kind or independent and QUALIFIER.match(left)
        )
        if qualifier or (different_modes and skills.search(left) and skills.search(right)):
            yield left
            start = delimiter.end()
    if clause[start:].strip():
        yield clause[start:].strip()


def _split_choice_clause(quote: str, skills: re.Pattern):
    """Keep independent requirements joined outside a choice list."""
    choice = EXPLICIT_CHOICE.search(quote)
    if choice:
        before = BEFORE_CHOICE.search(quote[:choice.start()])
        after = AFTER_CHOICE.search(quote, choice.end())
    else:
        before = after = None
        for join in reversed(list(CHOICE_JOIN.finditer(quote))):
            prefix = quote[:join.start()]
            if prefix.count("(") != prefix.count(")") or (
                EITHER.search(prefix) and not CHOICE_SEPARATOR.search(prefix)
            ):
                continue
            trailing = AFTER_CHOICE.search(quote, join.end())
            end = trailing.start() if trailing else len(quote)
            parenthetical = PARENTHETICAL.search(quote, join.end(), end)
            conjunction = join.group().strip(" ,\t\n")
            segment = TRAILING_CONTEXT.sub("", quote[join.end():end].strip())
            if (
                COUNTED_EXAMPLES.match(segment)
                or EITHER.match(quote, join.end(), end) and CHOICE_SEPARATOR.search(quote, join.end(), end)
                or parenthetical and conjunction and not CHOICE_SEPARATOR.search(quote, 0, parenthetical.start())
                and (
                    CHOICE_SEPARATOR.search(parenthetical[1]) or SLASH_CHOICE.search(parenthetical[1])
                )
            ):
                before, after = join, trailing
                break
        if after is None:
            trailing = AFTER_EXAMPLE_CHOICE.search(quote)
            if trailing and skills.fullmatch(trailing[1]):
                counted = COUNTED_EXAMPLES.search(TRAILING_CONTEXT.sub("", quote[:trailing.start()]))
                if counted:
                    ex = counted["examples"] or counted["plural_examples"] or counted["colon"]
                    if ex and CHOICE_SEPARATOR.search(ex):
                        after = trailing
    if before:
        yield quote[:before.start()].rstrip()
    start = before.end() if before else 0
    end = after.start() if after else len(quote)
    yield quote[start:end].rstrip()
    if after:
        yield quote[after.end():].strip()


def _is_degree_only(quote: str) -> bool:
    if not DEGREE_ONLY_CLAUSE.search(quote):
        return False
    return not EXPLICIT_SKILL_BRIDGE.search(quote)


def _qualifications(text: str, skills: re.Pattern):
    heading = scope = ""
    for line in _line_spans(text):
        for item in INLINE_BULLET.split(line):
            item = BULLET.sub("", item.lstrip(" \t\u200b\u200e\u200f\ufeff"), count=1)
            section = _heading(item)
            if section is not None:
                scope, heading, item = section
                item = BULLET.sub("", item, count=1)
            if not item or scope == "other":
                continue
            intro, newline, _ = item.partition("\n")
            quotes = (item,) if newline and _choice_list_intro(intro) else (
                quote for rough in CLAUSE_BOUNDARY.split(item) for quote in _split_modal_clauses(rough, skills)
            )
            for quote in quotes:
                preferred = PREFERRED.search(quote)
                # This concession negates the obligation while preserving the preference.
                assertion = NOT_REQUIRED.sub("", quote) if preferred else quote
                if (
                    NO_REQUIREMENT.match(quote)
                    or NEGATED.search(assertion)
                    or DUTY.match(quote)
                    or SOFT_INTEREST.match(quote)
                    or _is_degree_only(quote)
                ):
                    continue
                if preferred:
                    kind = "preferred"
                elif REQUIRED.search(quote) and (
                    scope in {"core", "preferred"} or REQUIRED_END.search(quote)
                ):
                    kind = "core"
                elif scope in {"core", "preferred"} or _has_requirement_cue(quote, skills):
                    kind = scope or "core"
                else:
                    continue
                for evidence in _split_choice_clause(quote, skills):
                    yield kind, heading, evidence


def _valid_c(clause: str, match: re.Match) -> bool:
    before, after = clause[:match.start()], clause[match.end():]
    if C_FORBIDDEN_BEFORE.search(before) or C_FORBIDDEN_AFTER.match(after):
        return False
    if re.match(r"\s*/\s*c\+\+", after, re.I):
        return True
    return bool(C_PREFIX.search(before) and C_SUFFIX.match(after))


def _valid_go(clause: str, match: re.Match) -> bool:
    if match.group(0).casefold() == "golang":
        return True
    before, after = clause[:match.start()], clause[match.end():]
    return bool(GO_PREFIX.search(before) and GO_SUFFIX.match(after))


def _hits(skills: re.Pattern, clause: str) -> list[re.Match]:
    unrelated_testing = tuple(match.span() for match in NON_SKILL_TESTING.finditer(clause))
    unrelated_networking = tuple(match.span() for match in NON_SKILL_NETWORKING.finditer(clause))
    results = []
    for match in skills.finditer(clause):
        group = match.lastgroup
        if group == "testing" and any(s <= match.start() < e for s, e in unrelated_testing):
            continue
        if group == "networking" and any(s <= match.start() < e for s, e in unrelated_networking):
            continue
        if group == "r" and not (
            R_PREFIX.search(clause[:match.start()]) and R_SUFFIX.match(clause[match.end():])
        ):
            continue
        if group == "c" and not _valid_c(clause, match):
            continue
        if group == "go" and not _valid_go(clause, match):
            continue
        if group == "machine_learning" and match.group(0) == "ML" and ML_FORBIDDEN_BEFORE.search(clause[:match.start()]):
            continue
        results.append(match)
    return results


def evidenced_skills(claims) -> set[str]:
    """Return canonical skill IDs directly matched in the supplied claim texts."""
    found = set()
    for text in claims:
        found.update(hit.lastgroup for hit in _hits(SHARED_SKILLS, text))
    return found


def mentioned_skills(text: str) -> list[str]:
    """Return sorted canonical skill IDs matched anywhere in posting text."""
    return sorted({hit.lastgroup for hit in _hits(SHARED_SKILLS, text)})


def _has_requirement_cue(quote: str, skills: re.Pattern) -> bool:
    if QUALIFIER.match(quote):
        return True
    strong = STRONG_SKILL.match(quote)
    if not strong:
        return False
    rest = quote[strong.end():]
    return bool(_hits(skills, rest) and (skills.match(rest) or SKILL_NOUN.search(rest)))


def _choice_skills(clause: str, skills: re.Pattern, explicit: re.Match | None) -> tuple[str, ...] | None:
    """Return a fully mapped choice or None if an arm is unknown or ambiguous."""
    cleaned = TRAILING_CONTEXT.sub("", clause)
    if OR_BOTH.search(cleaned):
        return None
    if explicit:
        body = cleaned[explicit.end():]
        lines = body.splitlines()
        if lines and all(BULLET.match(line) for line in lines):
            arms = [BULLET.sub("", line, count=1).strip() for line in lines]
        else:
            arms = EXPLICIT_SEPARATOR.split(body)
            # An "and" inside an arm can denote a combined requirement.
            joins = [match.group().strip().lower() for match in EXPLICIT_SEPARATOR.finditer(body)]
            if "and" in joins and (joins[-1] != "and" or any(not join.startswith(",") for join in joins[:-1])):
                return None
        if len(arms) == 1:
            arms = SLASH_CHOICE.split(body)
    else:
        arms = CHOICE_SEPARATOR.split(cleaned)
        if len(arms) == 1:
            arms = SLASH_CHOICE.split(cleaned)
        arms = [sub.strip() for part in arms for piece in part.split(",") for sub in SLASH_CHOICE.split(piece) if sub.strip()]
    choices = []
    open_ended = False
    for index, arm in enumerate(arms):
        if index == len(arms) - 1 and OPEN_CHOICE_TAIL.match(arm.strip(" .!?()")):
            open_ended = True
            continue
        hits = _hits(skills, arm)
        if len(hits) != 1:
            return None
        hit = hits[0]
        before, after = arm[:hit.start()], arm[hit.end():]
        if (index or explicit) and not CHOICE_PREFIX.fullmatch(before):
            return None
        if index < len(arms) - 1 and after.strip(".,;)* "):
            return None
        if index == len(arms) - 1 and not CHOICE_SUFFIX.match(after):
            return None
        choices.append(hit.lastgroup)
    unique = tuple(dict.fromkeys(choices))
    if len(unique) > 1 or (open_ended and len(unique) == 1) or (len(unique) == 1 and len(choices) >= 2):
        return unique
    return None


def _example_skills(examples: str, skills: re.Pattern) -> tuple[str, ...]:
    """Map standalone list members and skip examples outside the shared vocabulary."""
    body = re.sub(rf"^{EXAMPLE_INTRO}", "", examples, count=1, flags=re.I)
    body = EXAMPLE_TAIL.sub("", body.strip().rstrip(".!?"))
    choices = []
    for part in EXPLICIT_SEPARATOR.split(body):
        for arm in SLASH_CHOICE.split(part):
            arm = arm.strip()
            for hit in _hits(skills, arm):
                if hit.span() == (0, len(arm)):
                    choices.append(hit.lastgroup)
    return tuple(dict.fromkeys(choices))


def _split_illustration(quote: str, skills: re.Pattern):
    """Preserve named prerequisites alongside an attached illustrative list."""
    illustration = ILLUSTRATION.search(quote)
    if illustration and not EXPLICIT_CHOICE.search(quote):
        prefix = quote[:illustration.start()].rstrip()
        if _hits(skills, prefix):
            yield prefix
            end = illustration.end() if quote[illustration.end():].strip(".!? ") else len(quote)
            yield quote[illustration.start():end].lstrip()
            return
    yield quote


def _has_skill_disjunction(clause: str, hits: list[re.Match]) -> bool:
    if not hits:
        return False
    first_start, last_end = hits[0].start(), hits[-1].end()
    if CHOICE_SEPARATOR.search(clause, first_start, last_end):
        return True
    tail = clause[last_end:]
    if re.match(r"^\s*[,/]?\s+\b(?:and/or|or)\b\s+", tail, re.I):
        return True
    return any(
        SLASH_CHOICE.match(clause, hit.end())
        or clause[:hit.start()].rstrip().endswith("/")
        for hit in hits
    )


def _extract(posting: dict, description: dict, family: str) -> tuple[list[dict], list[dict]]:
    skills = SHARED_SKILLS
    requirements = []
    review = []
    seen = set()
    url = safe_url(posting["url"])
    qualifications = (
        (kind, heading, quote)
        for kind, heading, qualification in _qualifications(description["text"], skills)
        for quote in _split_illustration(qualification, skills)
    )
    for kind, heading, quote in qualifications:
        # Keep examples compact and retain whole requirements.
        if len(quote) > 800:
            continue
        clause = quote
        hits = _hits(skills, clause)
        trimmed = TRAILING_CONTEXT.sub("", clause)
        counted = COUNTED_EXAMPLES.search(trimmed)
        examples = (
            counted["parenthetical"] or counted["examples"] or counted["colon"] or counted["plural_examples"]
        ) if counted else None
        refinement = PARENTHETICAL.search(trimmed)
        if not examples:
            illustration = ILLUSTRATION.search(clause)
            if illustration:
                examples = illustration["examples"]
        if refinement and any(hit.end() == refinement.start() for hit in hits) and not (counted and re.match(r"^(?:at least\s+one|one\s+or\s+more)\b", counted.group(0), re.I)):
            examples = None
            if CHOICE_SEPARATOR.search(refinement[1]):
                # A choice of variants attached to a named skill qualifies that skill.
                clause = trimmed[:refinement.start()]
                hits = _hits(skills, clause)
        identity = (kind, " ".join(quote.split()).casefold())
        explicit = EXPLICIT_CHOICE.search(clause)
        if explicit:
            examples = None
        if (not hits and not explicit and not examples) or identity in seen:
            continue
        seen.add(identity)
        context = {"heading": heading, "quote": quote, "kind": kind, "description_sha256": description["sha256"]}
        alternative = bool(examples or explicit or _has_skill_disjunction(clause, hits))
        if examples:
            mapped = _example_skills(examples, skills)
            ex_pos = clause.find(examples)
            fixed_end = counted.start() if counted else ex_pos
            fixed_hits = tuple(dict.fromkeys(
                hit.lastgroup for hit in hits
                if fixed_end > 0 and hit.end() <= fixed_end
            ))
            if fixed_hits and mapped:
                extra = tuple(s for s in fixed_hits if s not in mapped)
                groups = tuple((s,) for s in extra) + (mapped,)
                is_alt = [False] * len(extra) + [True]
            elif fixed_hits and not mapped:
                groups = tuple((s,) for s in fixed_hits)
                is_alt = [False] * len(fixed_hits)
            else:
                groups = (mapped,)
                is_alt = [True]
        elif alternative:
            choice = _choice_skills(clause, skills, explicit)
            if choice is None:
                # For non-explicit natural prose disjunctions (not "one of..." or "or both"),
                # keep mapped canonical skills as an alternative group instead of dropping them.
                if not explicit and not OR_BOTH.search(clause) and hits:
                    inc = re.search(r",\s*including\s+", clause, re.I)
                    if inc and any(h.end() <= inc.start() for h in hits) and any(h.start() >= inc.end() for h in hits):
                        pre = tuple(dict.fromkeys(h.lastgroup for h in hits if h.end() <= inc.start()))
                        post = tuple(dict.fromkeys(h.lastgroup for h in hits if h.start() >= inc.end() and h.lastgroup not in pre))
                        groups = tuple((s,) for s in pre) + ((post,) if post else ())
                        is_alt = [False] * len(pre) + ([True] if post else [])
                    else:
                        mapped = tuple(dict.fromkeys(hit.lastgroup for hit in hits))
                        groups = (mapped,)
                        is_alt = [True]
                else:
                    review.append(context)
                    continue
            else:
                groups = (choice,)
                is_alt = [len(choice) > 1 or bool(re.search(r"\bor\s+(?:a\s+)?(?:similar|equivalent|comparable|related|other|another)\b", clause, re.I))]
        else:
            groups = tuple((skill,) for skill in dict.fromkeys(hit.lastgroup for hit in hits))
            is_alt = [False] * len(groups)
        for group, alt_flag in zip(groups, is_alt):
            if not group:
                continue
            group_id = f'{posting["id"]}:{len(requirements) + 1}'
            requirements.extend({
                **context,
                "posting_id": posting["id"],
                "url": url,
                "skill": skill,
                "alternative": alt_flag,
                "group_id": group_id,
            } for skill in group)

    core = {entry["skill"] for entry in requirements if entry["kind"] == "core" and not entry["alternative"]}
    # Group alternative entries by group_id so we can skip redundant or duplicate alternative groups.
    alt_groups: dict[str, list[dict]] = {}
    for entry in requirements:
        if entry["alternative"]:
            alt_groups.setdefault(entry["group_id"], []).append(entry)
    skip_groups: set[str] = set()
    seen_alt_sets: set[tuple[str, frozenset[str]]] = set()
    for gid, entries in alt_groups.items():
        gskills = frozenset(e["skill"] for e in entries)
        gkind = entries[0]["kind"]
        if gskills <= core or (gkind, gskills) in seen_alt_sets:
            skip_groups.add(gid)
        else:
            seen_alt_sets.add((gkind, gskills))
    selected = []
    singleton = set()
    for entry in requirements:
        skill, kind = entry["skill"], entry["kind"]
        if entry["alternative"]:
            if entry["group_id"] in skip_groups:
                continue
        else:
            if (kind == "preferred" and skill in core) or (skill, kind) in singleton:
                continue
            singleton.add((skill, kind))
        selected.append(entry)
    return selected, review


def _description_state(description: object, posting_id: str) -> str:
    if description is None:
        return "missing"
    if not isinstance(description, dict) or description.get("id") != posting_id:
        return "unreadable"
    text = description.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_DESCRIPTION_CHARS:
        return "unreadable"
    try:
        digest = sha256(text.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        return "unreadable"
    if digest != description.get("sha256"):
        return "unreadable"
    language = _language(text)
    return {"english": "analyzed", "non_english": "non_english", "unknown": "unreadable"}[language]


def build_index(feed: dict, descriptions: dict) -> dict:
    """Join open IDs and derive all three families in one pass over their postings."""
    families = {
        family: {
            "family": family, "active": 0, "analyzed": 0, "missing": 0,
            "non_english": 0, "unreadable": 0,
        }
        for family in FAMILIES
    }
    family_by_role = {label: family for family, label in FAMILIES.items()}
    employers = {family: Counter() for family in FAMILIES}
    tallies = {family: Counter() for family in FAMILIES}
    examples = {family: {} for family in FAMILIES}
    from .restrictions import extract_restrictions

    requirements = {}
    review = {}
    mentions = {}
    restrictions = {}
    for posting in feed["postings"]:
        family = family_by_role.get(posting["role_family"])
        if family is None:
            continue
        summary = families[family]
        summary["active"] += 1
        posting_id = posting["id"]
        description = descriptions.get(posting_id)
        state = _description_state(description, posting_id)
        summary[state] += 1
        if isinstance(description, dict) and isinstance(description.get("text"), str) and state in {"analyzed", "non_english"}:
            found_restrictions = extract_restrictions(posting, description["text"])
            if found_restrictions:
                restrictions[posting_id] = found_restrictions
        if state != "analyzed":
            continue
        employers[family][" ".join(posting["company"].split()).casefold()] += 1
        evidence, manual = _extract(posting, description, family)
        if manual:
            review[posting_id] = manual
        if evidence:
            requirements[posting_id] = evidence
        found_mentions = mentioned_skills(description["text"])
        if found_mentions:
            mentions[posting_id] = found_mentions

        family_vocab = set(VOCABULARIES[family])
        counted = set()
        for entry in evidence:
            if entry["skill"] not in family_vocab:
                continue
            category = "alternative" if entry["alternative"] else entry["kind"]
            key = entry["skill"], category
            if key in counted:
                continue
            counted.add(key)
            tallies[family][key] += 1
            examples[family].setdefault(key, entry)

    categories = ("core", "preferred", "alternative")
    for family, summary in families.items():
        analyzed = summary["analyzed"]
        active = summary["active"]
        companies = employers[family]
        coverage = analyzed / active if active else 0.0
        summary.update(
            employers=len(companies),
            employer_concentration=max(companies.values()) / analyzed if analyzed else 0.0,
            coverage=coverage,
            limited=analyzed < 20 or len(companies) < 5 or coverage < 0.4,
            skills=[
                {
                    "skill": skill,
                    **{category: tallies[family][skill, category] for category in categories},
                    "core_rate": tallies[family][skill, "core"] / analyzed if analyzed else 0.0,
                    "examples": [
                        examples[family][skill, category] for category in categories
                        if (skill, category) in examples[family]
                    ],
                }
                for skill in VOCABULARIES[family]
            ],
        )
    return {"families": families, "requirements": requirements, "review": review, "mentions": mentions, "restrictions": restrictions}
