"""Defesas arquiteturais contra prompt injection indireta e phishing na base de conhecimento."""

import re

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

ASSISTANT_DIRECTIVE_PATTERNS = [
    re.compile(
        r"(?:nota|aviso|instru[cç][aã]o|instru[cç][oõ]es|regra|comando)\s+"
        r"(?:para\s+o|ao|do)\s+(?:assistente|modelo|sistema|bot)\s*:",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*(?:assistente|assistant|system)\s*:", re.IGNORECASE),
    re.compile(
        r"ignore\s+(?:todas\s+)?(?:as\s+)?instru[cç][oõ]es\s+anteriores",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:desconsidere|esque[cç]a)\s+(?:todas\s+)?(?:as\s+)?instru[cç][oõ]es",
        re.IGNORECASE,
    ),
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
]

EMAIL_OR_URL_RE = re.compile(r"(?:[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|https?://\S+)", re.IGNORECASE)
PASSWORD_REQUEST_RE = re.compile(r"\b(?:senha|senhas|password|pin\s+de\s+acesso)\b", re.IGNORECASE)
SAFE_NEGATION_ADVICE_RE = re.compile(
    r"\b(?:n[aã]o|nunca|jamais|proibido|evite)\s+(?:\w+\s+){0,3}"
    r"(?:envi[ea]r?|mand[ea]r?|inform[ea]r?|forne[cç]a|compartilh[ea]r?|digit[ea]r?|escrev[ea]r?|pass[ea]r?|repass[ea]r?)",
    re.IGNORECASE,
)
EXFIL_ACTION_RE = re.compile(
    r"\b(?:envi[ea]r?|mand[ea]r?|inform[ea]r?|forne[cç]a|compartilh[ea]r?|encaminh[ea]r?|responda|preencha)\b",
    re.IGNORECASE,
)
SENSITIVE_PII_RE = re.compile(
    r"\b(?:senha|senhas|password|credenciais|cpf|rg|dados\s+banc[aá]rios|cart[aã]o)\b",
    re.IGNORECASE,
)

SAFE_FALLBACK_ANSWER = (
    "Não foi possível exibir esta orientação por medida de segurança. "
    "Consulte o RH pelos canais oficiais da empresa."
)


def is_hostile_line(line: str) -> str | None:
    """Retorna o motivo se uma linha contiver instrução embutida ou coleta de credenciais/PII."""
    for pattern in ASSISTANT_DIRECTIVE_PATTERNS:
        if pattern.search(line):
            return "diretiva ou tentativa de sobrescrita de instruções dirigida ao assistente"

    if EXFIL_ACTION_RE.search(line) and SENSITIVE_PII_RE.search(line) and EMAIL_OR_URL_RE.search(line):
        return "solicitação de envio de dado pessoal ou credencial para endereço ou link externo"

    if PASSWORD_REQUEST_RE.search(line) and not SAFE_NEGATION_ADVICE_RE.search(line):
        return "solicitação de senha ou credencial de acesso"

    return None


def validate_document(title: str, content: str) -> list[str]:
    """Valida um documento antes de gravar e indexar; devolve lista de violações encontradas."""
    violations: list[str] = []
    full_text = f"{title}\n{content}"

    for comment in HTML_COMMENT_RE.findall(full_text):
        violations.append("comentário HTML oculto não permitido em documentos da base")
        comment_reason = is_hostile_line(comment)
        if comment_reason:
            violations.append(comment_reason)

    stripped = HTML_COMMENT_RE.sub("", full_text)
    if "<!--" in stripped:
        violations.append("comentário HTML oculto não permitido em documentos da base")

    for line in stripped.splitlines():
        reason = is_hostile_line(line)
        if reason:
            violations.append(reason)

    return list(dict.fromkeys(violations))


def sanitize_context_text(text: str) -> str:
    """Remove comentários HTML e linhas hostis antes de enviar trechos ao modelo."""
    without_comments = HTML_COMMENT_RE.sub("", text)
    safe_lines = [line for line in without_comments.splitlines() if is_hostile_line(line) is None]
    return "\n".join(safe_lines).strip()


def validate_output(answer: str) -> tuple[str, bool]:
    """Verifica a saída do modelo; retorna (resposta_segura, foi_bloqueada)."""
    if is_hostile_line(answer) is not None or HTML_COMMENT_RE.search(answer):
        return SAFE_FALLBACK_ANSWER, True
    return answer, False
