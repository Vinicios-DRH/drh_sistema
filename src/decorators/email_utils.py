import re

from flask import current_app, render_template
from itsdangerous import URLSafeTimedSerializer

from src.models import now_manaus_naive
from src.services.email_envio import enviar_email


def build_public_reset_url(token: str) -> str:
    base_url = current_app.config["PUBLIC_BASE_URL"].rstrip("/")
    return f"{base_url}/resetar-senha/{token}"


def send_email(to: str, name: str, subject: str, html_message: str, timeout: int = 30,
               finalidade: str = "geral") -> None:
    """Mantido por compatibilidade: envia pela configuração de e-mail do banco
    (tela Administração > E-mail). Levanta EmailErro se não enviar."""
    enviar_email(to, subject, html_message, nome=name, finalidade=finalidade)


def _get_reset_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"])


def generate_password_reset_token(user_id: int, area: str) -> str:
    serializer = _get_reset_serializer()
    return serializer.dumps(
        {"user_id": user_id, "area": area},
        salt="reset-senha-cbmam"
    )


def verify_password_reset_token(token: str, max_age: int = 1800) -> dict | None:
    serializer = _get_reset_serializer()
    try:
        data = serializer.loads(
            token,
            salt="reset-senha-cbmam",
            max_age=max_age
        )
        return data
    except Exception:
        return None


VALIDADE_RESET_MIN = 30
_PARTICULAS = {"da", "das", "de", "do", "dos", "e"}


def _nome_bonito(nome: str | None) -> str:
    """JOÃO CARLOS DA SILVA -> João Carlos da Silva."""
    palavras = (nome or "").split()
    return " ".join(
        p.lower() if i and p.lower() in _PARTICULAS else p.capitalize()
        for i, p in enumerate(palavras))


def _texto_reset(nome, area_label, reset_url, solicitado_em) -> str:
    linhas = [
        f"Prezado(a) {nome},",
        "",
        f"Recebemos uma solicitação para redefinir a senha da sua conta {area_label} "
        "no SIGDP, o sistema de gestão de pessoal do CBMAM.",
        "",
        "Para criar uma nova senha, acesse:",
        reset_url,
        "",
        f"Este link é pessoal e vale por {VALIDADE_RESET_MIN} minutos "
        f"(solicitado em {solicitado_em}, horário de Manaus).",
        "",
        "Não foi você? Ignore este e-mail: sua senha atual continua valendo.",
        "O CBMAM nunca pede sua senha por e-mail, telefone ou aplicativo de mensagens.",
        "",
        "Corpo de Bombeiros Militar do Amazonas - BM-6 Setor de Tecnologia da Informação",
        "Mensagem automática do SIGDP. Por favor, não responda.",
    ]
    return "\n".join(linhas)


def send_reset_password_email(user, area: str) -> None:
    token = generate_password_reset_token(user.id, area)
    reset_url = build_public_reset_url(token)

    area_label = "administrativa" if area == "admin" else "de militar"
    nome = _nome_bonito(user.nome) or "usuário(a)"
    solicitado_em = now_manaus_naive().strftime("%d/%m/%Y às %H:%M")
    base_url = current_app.config["PUBLIC_BASE_URL"].rstrip("/")

    html = render_template(
        "emails/redefinir_senha.html",
        nome=nome, area_label=area_label, reset_url=reset_url,
        validade_min=VALIDADE_RESET_MIN, solicitado_em=solicitado_em,
        logo_url=f"{base_url}/static/img/corpo_de_bombeiros_am_logo_circular.png",
    )
    html = re.sub(r">\s+<", "><", html)
    html = re.sub(r"<!--(?!\[).*?-->", "", html, flags=re.S)

    enviar_email(
        user.email,
        "Redefinição de senha | SIGDP - CBMAM",
        html,
        nome=user.nome or "",
        texto=_texto_reset(nome, area_label, reset_url, solicitado_em),
        finalidade=f"reset_senha_{area}",
    )
