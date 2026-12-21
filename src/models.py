from flask import request
import os
import re
import pytz
from sqlalchemy.orm import backref, foreign, column_property
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy import not_ as _sa_not
from sqlalchemy.types import TypeDecorator

from src import database, login_manager
from flask_login import UserMixin
from datetime import date, datetime, timezone
from sqlalchemy.event import listens_for
from sqlalchemy import func, CheckConstraint, text, Index
from sqlalchemy.dialects.postgresql import JSONB, UUID

from zoneinfo import ZoneInfo

MANAUS_TZ = ZoneInfo("America/Manaus")


def now_manaus_naive() -> datetime:
    # pega agora em Manaus e remove tzinfo pra armazenar em coluna DateTime (sem timezone)
    return datetime.now(MANAUS_TZ).replace(tzinfo=None)


# Posto, quadro e OBM são as tabelas do SIGA (os ids são os mesmos do SIGDP).
class PostoGrad(database.Model):
    __tablename__ = "posto_graduacao"
    id = database.Column(database.Integer, primary_key=True)
    sigla = database.Column(database.String(100))
    nomePostoGrad = database.Column(database.String(100))
    usuario = database.relationship(
        'Militar', backref='posto_grad_militar', lazy=True, viewonly=True)


class Quadro(database.Model):
    __tablename__ = "quadro"
    id = database.Column(database.Integer, primary_key=True)
    # No SIGA: `sigla` (era `quadro` no SIGDP) e `nomeQuadro` (era `descricao`).
    quadro = database.Column("sigla", database.String(100))
    descricao = database.Column("nomeQuadro", database.String(100))
    usuario = database.relationship(
        'Militar', backref='quadro_militar', lazy=True, viewonly=True)


class Obm(database.Model):
    __tablename__ = "obm"
    id = database.Column(database.Integer, primary_key=True)
    sigla = database.Column(database.String(100))
    # Obrigatório no SIGA; OBM criada pelo SIGDP nasce com o nome = sigla.
    nomeObm = database.Column(
        "nomeObm", database.String(100), nullable=False,
        default=lambda ctx: ctx.get_current_parameters().get("sigla"))
    cidade = database.Column(database.String(100))
    endereco = database.Column(database.String(200))
    militares_obms = database.relationship(
        'MilitarObmFuncao', back_populates='obm', lazy=True)


class Funcao(database.Model):
    __tablename__ = "sigdp_funcao"
    id = database.Column(database.Integer, primary_key=True)
    ocupacao = database.Column(database.String(80))
    militares_funcoes = database.relationship(
        'MilitarObmFuncao', back_populates='funcao', lazy=True)


class Localidade(database.Model):
    __tablename__ = "localidade"
    id = database.Column(database.Integer, primary_key=True)
    sigla = database.Column(database.String(50))
    militar = database.relationship(
        'Militar', backref='localidade_militares', lazy=True)


class EstadoCivil(database.Model):
    __tablename__ = "sigdp_estado_civil"
    id = database.Column(database.Integer, primary_key=True)
    estado = database.Column(database.String(50))
    # Estado civil fica gravado por extenso na ficha do SIGA
    # (servidor_publico.estado_civil); esta tabela só lista as opções.


class Especialidade(database.Model):
    __tablename__ = "especialidade"
    id = database.Column(database.Integer, primary_key=True)
    ocupacao = database.Column(database.String(50))
    militar = database.relationship(
        'Militar', backref='especialidade_militar', lazy=True)


class Destino(database.Model):
    __tablename__ = "destino"
    id = database.Column(database.Integer, primary_key=True)
    local = database.Column(database.String(50))
    militar = database.relationship(
        'Militar', backref='destino_militar', lazy=True)


class Modalidade(database.Model):
    __tablename__ = "modalidade"

    id = database.Column(database.Integer, primary_key=True)
    descricao = database.Column(database.String(50))

    militares = database.relationship(
        "Militar",
        foreign_keys="Militar.modalidade_id",
        back_populates="modalidade"
    )

    militares_modalidade2 = database.relationship(
        "Militar",
        foreign_keys="Militar.modalidade2_id",
        back_populates="modalidade2"
    )


class Motivo(database.Model):
    __tablename__ = "motivo"

    id = database.Column(database.Integer, primary_key=True)
    descricao = database.Column(database.String(50))

    militares = database.relationship(
        "Militar",
        foreign_keys="Militar.motivo_id",
        back_populates="motivo"
    )

    militares_motivo2 = database.relationship(
        "Militar",
        foreign_keys="Militar.motivo2_id",
        back_populates="motivo2"
    )


class PublicacaoBg(database.Model):
    __tablename__ = "sigdp_publicacaobg"
    id = database.Column(database.Integer, primary_key=True)
    boletim_geral = database.Column(database.String(100))
    # Tipo de BG, como transferência, promoção, etc.
    tipo_bg = database.Column(database.String(50))
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    militar = database.relationship(
        'Militar', backref='bg_publicacao', overlaps="militar_publicacoes_bg")


# Militares agregados/à disposição na Defesa Civil não têm vencimento — a
# corporação permite que fiquem lá indefinidamente, então nem a Disposição
# nem a Agregação "vencem" por data pra eles (ver atualizar_status abaixo em
# MilitaresADisposicao/MilitaresAgregados, e a exclusão correspondente em
# listar_pendencias_disposicao_vencida, em militar_situacao_service.py).
DESTINO_DEFESA_CIVIL_ID = 2  # DEFESA CIVIL (id do SIGA)


class MilitaresADisposicao(database.Model):
    __tablename__ = "sigdp_militares_a_disposicao"
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))
    quadro_id = database.Column(
        database.Integer, database.ForeignKey('quadro.id'))
    destino_id = database.Column(
        database.Integer, database.ForeignKey('destino.id'))
    modalidade_id = database.Column(
        database.Integer, database.ForeignKey('modalidade.id'))
    inicio_periodo = database.Column(database.Date)
    fim_periodo_disposicao = database.Column(database.Date)
    status = database.Column(database.String(50))
    publicacao_bg_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_publicacaobg.id'))

    # True quando este registro foi criado como "situação extra" (fora da
    # situação principal, ver src.services.militar_situacao_service). Marca
    # quem é candidato à promoção automática quando o início chegar.
    situacao_extra = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))

    email_30_dias_enviado_disposicao = database.Column(
        database.Boolean, default=False)
    email_15_dias_enviado_disposicao = database.Column(
        database.Boolean, default=False)

    militar = database.relationship('Militar', backref='militar_disposicao')
    posto_grad = database.relationship('PostoGrad')
    quadro = database.relationship('Quadro')
    destino = database.relationship('Destino')
    modalidade = database.relationship('Modalidade')
    publicacao_bg = database.relationship(
        'PublicacaoBg', overlaps="militar,bg_publicacao")

    def atualizar_status(self):
        hoje = datetime.today().date()

        # Prioridade para "já venceu": mesmo que o início nunca tenha sido
        # preenchido direito, um término no passado encerra a disposição.
        #
        # Defesa Civil nunca vence sozinha (ver sincronizar_blocos_funcionais,
        # que nunca deixa `fim_periodo_disposicao` ser preenchido enquanto o
        # destino continuar Defesa Civil) — mas se este registro TEM um fim
        # preenchido, é porque foi encerrado de verdade (o militar saiu de
        # lá, `encerrar_disposicao_vigente` fechou), e esse fim tem que valer
        # normalmente. Por isso aqui NÃO tem exceção pra Defesa Civil: a
        # exceção mora na hora de gravar o fim, não na hora de decidir status.
        if self.fim_periodo_disposicao and self.fim_periodo_disposicao < hoje:
            self.status = 'Venceu'
            return

        if not self.inicio_periodo:
            self.status = 'Inativo'
            return

        if self.fim_periodo_disposicao:
            if self.inicio_periodo <= hoje <= self.fim_periodo_disposicao:
                self.status = 'Vigente'
            else:
                self.status = 'A iniciar'
        else:
            self.status = 'Vigente' if self.inicio_periodo <= hoje else 'A iniciar'


class MilitaresAgregados(database.Model):
    __tablename__ = "sigdp_militares_agregados"
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))
    quadro_id = database.Column(
        database.Integer, database.ForeignKey('quadro.id'))
    destino_id = database.Column(
        database.Integer, database.ForeignKey('destino.id'))
    modalidade_id = database.Column(
        database.Integer, database.ForeignKey('modalidade.id'))
    inicio_periodo = database.Column(database.Date)
    fim_periodo_agregacao = database.Column(database.Date)
    status = database.Column(database.String(50))
    publicacao_bg_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_publicacaobg.id'))

    # True quando este registro foi criado como "situação extra" (fora da
    # situação principal, ver src.services.militar_situacao_service). Marca
    # quem é candidato à promoção automática quando o início chegar.
    situacao_extra = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))

    email_30_dias_enviado = database.Column(database.Boolean, default=False)
    email_15_dias_enviado = database.Column(database.Boolean, default=False)

    militar = database.relationship('Militar', backref='militar_agregado')
    posto_grad = database.relationship('PostoGrad')
    quadro = database.relationship('Quadro')
    destino = database.relationship('Destino')
    modalidade = database.relationship('Modalidade')
    publicacao_bg = database.relationship('PublicacaoBg')

    def atualizar_status(self):
        hoje = datetime.today().date()

        # Prioridade para "já terminou": mesmo que o início nunca tenha sido
        # preenchido direito, um término no passado encerra a agregação.
        #
        # Sem exceção pra Defesa Civil aqui — ver nota em
        # MilitaresADisposicao.atualizar_status: a exceção mora na hora de
        # gravar o fim (sincronizar_blocos_funcionais), não aqui.
        if self.fim_periodo_agregacao and self.fim_periodo_agregacao < hoje:
            self.status = 'Término de Agregação'
            return

        if not self.inicio_periodo:
            self.status = 'Inativo'
            return

        if self.fim_periodo_agregacao:
            if self.inicio_periodo <= hoje <= self.fim_periodo_agregacao:
                self.status = 'Vigente'
            else:
                self.status = 'A iniciar'
        else:
            self.status = 'Vigente' if self.inicio_periodo <= hoje else 'A iniciar'


@listens_for(MilitaresAgregados, 'before_insert')
def militares_agregados_before_insert(mapper, connection, target):
    target.atualizar_status()


@listens_for(MilitaresAgregados, 'before_update')
def militares_agregados_before_update(mapper, connection, target):
    target.atualizar_status()


class LicencaEspecial(database.Model):
    __tablename__ = "sigdp_licenca_especial"
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))
    quadro_id = database.Column(
        database.Integer, database.ForeignKey('quadro.id'))
    destino_id = database.Column(
        database.Integer, database.ForeignKey('destino.id'))
    modalidade_id = database.Column(
        database.Integer, database.ForeignKey('modalidade.id'))
    inicio_periodo_le = database.Column(database.Date)
    fim_periodo_le = database.Column(database.Date)
    status = database.Column(database.String(50))
    publicacao_bg_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_publicacaobg.id'))

    # True quando este registro foi criado como "situação extra" (fora da
    # situação principal, ver src.services.militar_situacao_service). Marca
    # quem é candidato à promoção automática quando o início chegar.
    situacao_extra = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))

    email_30_dias_enviado_le = database.Column(database.Boolean, default=False)
    email_15_dias_enviado_le = database.Column(database.Boolean, default=False)

    militar = database.relationship('Militar', backref='militar_le')
    posto_grad = database.relationship('PostoGrad')
    quadro = database.relationship('Quadro')
    destino = database.relationship('Destino')
    modalidade = database.relationship('Modalidade')
    publicacao_bg = database.relationship('PublicacaoBg')

    def atualizar_status(self):
        today = date.today()

        if not self.inicio_periodo_le:
            self.status = "A iniciar"
            return

        if today < self.inicio_periodo_le:
            self.status = "A iniciar"
            return

        if self.fim_periodo_le and today > self.fim_periodo_le:
            self.status = "Término da Licença Especial"
            return

        self.status = "Vigente"


@listens_for(LicencaEspecial, "before_insert")
def licenca_especial_before_insert(mapper, connection, target):
    target.atualizar_status()


@listens_for(LicencaEspecial, "before_update")
def licenca_especial_before_update(mapper, connection, target):
    target.atualizar_status()


class LicencaParaTratamentoDeSaude(database.Model):
    __tablename__ = "sigdp_licenca_para_tratamento_de_saude"
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))
    quadro_id = database.Column(
        database.Integer, database.ForeignKey('quadro.id'))
    destino_id = database.Column(
        database.Integer, database.ForeignKey('destino.id'))
    modalidade_id = database.Column(
        database.Integer, database.ForeignKey('modalidade.id'))
    inicio_periodo_lts = database.Column(database.Date)
    fim_periodo_lts = database.Column(database.Date)
    status = database.Column(database.String(50))
    publicacao_bg_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_publicacaobg.id'))

    # True quando este registro foi criado como "situação extra" (fora da
    # situação principal, ver src.services.militar_situacao_service). Marca
    # quem é candidato à promoção automática quando o início chegar.
    situacao_extra = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))

    email_30_dias_enviado_lts = database.Column(
        database.Boolean, default=False)
    email_15_dias_enviado_lts = database.Column(
        database.Boolean, default=False)

    militar = database.relationship('Militar', backref='militar_lts')
    posto_grad = database.relationship('PostoGrad')
    quadro = database.relationship('Quadro')
    destino = database.relationship('Destino')
    modalidade = database.relationship('Modalidade')
    publicacao_bg = database.relationship('PublicacaoBg')

    def atualizar_status(self):
        today = date.today()

        # Prioridade para "já terminou": mesmo que o início nunca tenha sido
        # preenchido direito, um término no passado encerra a licença.
        if self.fim_periodo_lts and today > self.fim_periodo_lts:
            self.status = "Término da Licença para Tratamento de Saúde"
            return

        if not self.inicio_periodo_lts:
            self.status = "A iniciar"
            return

        if today < self.inicio_periodo_lts:
            self.status = "A iniciar"
            return

        self.status = "Vigente"


@listens_for(LicencaParaTratamentoDeSaude, "before_insert")
def licenca_lts_before_insert(mapper, connection, target):
    target.atualizar_status()


@listens_for(LicencaParaTratamentoDeSaude, "before_update")
def licenca_lts_before_update(mapper, connection, target):
    target.atualizar_status()


class FuncaoUser(database.Model):
    __tablename__ = "sigdp_funcao_user"
    id = database.Column(database.Integer, primary_key=True)
    ocupacao = database.Column(database.String(50))
    user = database.relationship('User', backref='user_funcao')


@login_manager.user_loader
def load_usuario(id_usuario):
    return User.query.get(int(id_usuario))


# Tipo de conta (User.tipo_perfil). O mesmo militar pode ter uma conta de
# cada tipo: ADMIN pra gestão (chefe, DP...) e MILITAR pra área do militar
# (atualização cadastral). A função (funcao_user_id) diz o papel dentro dela.
PERFIL_ADMIN = "ADMIN"
PERFIL_MILITAR = "MILITAR"
PERFIL_EXTERNO = "EXTERNO"

FUNCAO_ATUALIZACAO_CADASTRAL_ID = 12
FUNCAO_PUBLICO_EXTERNO_ID = 14


def perfil_da_funcao(funcao_user_id):
    """Tipo de conta que uma função pede."""
    try:
        funcao_user_id = int(funcao_user_id)
    except (TypeError, ValueError):
        return PERFIL_ADMIN
    if funcao_user_id == FUNCAO_ATUALIZACAO_CADASTRAL_ID:
        return PERFIL_MILITAR
    if funcao_user_id == FUNCAO_PUBLICO_EXTERNO_ID:
        return PERFIL_EXTERNO
    return PERFIL_ADMIN


class UsuarioSiga(database.Model):
    """Conta de acesso do SIGA (tabela `usuario`). É dela a senha que vale
    para entrar no SIGA e no SIGDP: um login só."""
    __tablename__ = "usuario"
    id = database.Column(database.Integer, primary_key=True)
    servidor_publico_id = database.Column(database.Integer, nullable=False, unique=True)
    senha_hash = database.Column(database.String(255), nullable=False)
    is_active = database.Column(database.Boolean, nullable=False, default=True)
    is_superuser = database.Column(database.Boolean, nullable=False, default=False)
    ultimo_acesso = database.Column(database.DateTime)
    created_at = database.Column(database.DateTime, nullable=False, default=now_manaus_naive)
    updated_at = database.Column(database.DateTime, nullable=False, default=now_manaus_naive,
                                 onupdate=now_manaus_naive)


class User(database.Model, UserMixin):
    """Perfil de acesso ao SIGDP (tabela `sigdp_user`).

    Continua igual ao que era (o mesmo militar pode ter perfil ADMIN e
    MILITAR, cada um com a sua função/OBMs/permissões), com uma diferença:
    a SENHA é a da conta do SIGA (`usuario_id`). Ler `user.senha` devolve o
    hash da conta do SIGA; gravar `user.senha = ...` troca a senha da conta
    do SIGA (e cria a conta lá se a pessoa tem ficha mas ainda não tem conta).
    Só quem não tem ficha no SIGA (público externo) guarda senha aqui.
    """
    __tablename__ = "sigdp_user"
    id = database.Column(database.Integer, primary_key=True)
    nome = database.Column(database.String(100))
    email = database.Column(database.String(50))
    # NÃO usa mais unique aqui
    cpf = database.Column(database.String(50), index=True)
    # CPF só números. Único por tipo de conta, não globalmente (ver
    # uq_user_cpf_norm_tipo) — um militar pode ter conta ADMIN e MILITAR.
    cpf_norm = database.Column(database.String(11), index=True)

    tipo_perfil = database.Column(database.String(20), default=PERFIL_MILITAR)
    # "MILITAR" | "ADMIN" | "EXTERNO"

    militar_id = database.Column(
        database.Integer, database.ForeignKey("servidor_publico.id"), index=True)

    # Conta do SIGA (a senha que vale).
    usuario_id = database.Column(database.Integer, database.ForeignKey("usuario.id"), index=True)
    # Senha guardada no SIGDP: só para quem não tem ficha no SIGA.
    senha_local = database.Column("senha", database.String(500))

    funcao_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_funcao_user.id'))
    obm_id_1 = database.Column(database.Integer, database.ForeignKey('obm.id'))
    obm_id_2 = database.Column(database.Integer, database.ForeignKey('obm.id'))
    localidade_id = database.Column(
        database.Integer, database.ForeignKey('localidade.id'))

    ip_address = database.Column(database.String(45))
    data_criacao = database.Column(
        database.DateTime, default=now_manaus_naive)
    data_ultimo_acesso = database.Column(
        database.DateTime, default=now_manaus_naive)
    endereco_acesso = database.Column(database.String(100))
    ativo = database.Column(database.Boolean, default=True, nullable=False)
    obm1 = database.relationship('Obm', foreign_keys=[obm_id_1])
    obm2 = database.relationship('Obm', foreign_keys=[obm_id_2])
    funcao_user = database.relationship(
        'FuncaoUser', foreign_keys=[funcao_user_id])
    localidade = database.relationship(
        'Localidade', foreign_keys=[localidade_id])
    permissoes = database.relationship(
        "UserPermissao", backref="user", lazy="select")
    militar = database.relationship('Militar', foreign_keys=[militar_id])
    conta_siga = database.relationship('UsuarioSiga', foreign_keys=[usuario_id])

    __table_args__ = (
        Index(
            "uq_user_cpf_norm_tipo", "cpf_norm", "tipo_perfil", unique=True,
            postgresql_where=text(
                "cpf_norm IS NOT NULL AND tipo_perfil IS NOT NULL"),
        ),
    )

    # ---- senha única (SIGA) ----------------------------------------------
    def _ligar_conta_siga(self):
        """Acha a conta do SIGA desta pessoa pelo CPF, se ainda não está ligada."""
        if self.usuario_id:
            return self.conta_siga
        digitos = re.sub(r"\D", "", self.cpf_norm or self.cpf or "")
        if not digitos:
            return None
        conta = (
            UsuarioSiga.query
            .join(servidor_publico_siga, servidor_publico_siga.c.id == UsuarioSiga.servidor_publico_id)
            .filter(servidor_publico_siga.c.cpf == digitos)
            .first()
        )
        if conta is not None:
            self.usuario_id = conta.id
            self.conta_siga = conta
        return conta

    @property
    def senha(self):
        conta = self._ligar_conta_siga()
        if conta is not None:
            return conta.senha_hash
        return self.senha_local

    @senha.setter
    def senha(self, novo_hash):
        # Fica pendente até o flush: no construtor o CPF pode vir depois da senha.
        self.__dict__["_senha_nova"] = novo_hash
        self.senha_local = novo_hash

    @classmethod
    def contas_por_cpf(cls, cpf):
        """Todas as contas do CPF (com ou sem máscara), contas ADMIN primeiro."""
        cpf = (cpf or "").strip()
        digitos = re.sub(r"\D", "", cpf)
        if not digitos:
            return []
        return (
            cls.query
            .filter((cls.cpf == cpf) | (cls.cpf_norm == digitos))
            .order_by((cls.tipo_perfil == PERFIL_ADMIN).desc(), cls.id)
            .all()
        )

    @classmethod
    def conta_por_cpf(cls, cpf, perfil):
        """Conta do CPF no tipo pedido. Se o CPF só tem conta de outro tipo,
        devolve ela — quem tem uma conta só continua entrando por qualquer login."""
        contas = cls.contas_por_cpf(cpf)
        for conta in contas:
            if conta.tipo_perfil == perfil:
                return conta
        return contas[0] if contas else None

    def outra_conta(self, perfil):
        """Conta desse mesmo CPF no tipo pedido, se for outra que não esta."""
        for conta in User.contas_por_cpf(self.cpf):
            if conta.id != self.id and conta.tipo_perfil == perfil:
                return conta
        return None


@listens_for(User, "before_insert")
@listens_for(User, "before_update")
def user_sincroniza_cpf_norm(mapper, connection, target):
    # cpf_norm é o que garante 1 conta por tipo; não pode ficar pra trás do cpf.
    if target.cpf:
        target.cpf_norm = re.sub(r"\D", "", target.cpf)


@listens_for(User, "before_insert")
@listens_for(User, "before_update")
def user_grava_senha_no_siga(mapper, connection, target):
    """A senha nova vai para a conta do SIGA (criando a conta, se a pessoa
    tem ficha no SIGA e ainda não tem conta). Sem ficha: fica no SIGDP."""
    nova = target.__dict__.pop("_senha_nova", None)
    if nova is None:
        return
    sp = servidor_publico_siga
    usuario = UsuarioSiga.__table__
    agora = now_manaus_naive()
    conta_id = target.usuario_id
    if conta_id is None:
        digitos = re.sub(r"\D", "", target.cpf_norm or target.cpf or "")
        servidor_id = target.militar_id
        if servidor_id is None and digitos:
            servidor_id = connection.execute(
                database.select(sp.c.id).where(sp.c.cpf == digitos)
            ).scalar()
        if servidor_id is not None:
            conta_id = connection.execute(
                database.select(usuario.c.id).where(usuario.c.servidor_publico_id == servidor_id)
            ).scalar()
            if conta_id is None:
                conta_id = connection.execute(usuario.insert().values(
                    servidor_publico_id=servidor_id, senha_hash=nova, is_active=True,
                    is_superuser=False, created_at=agora, updated_at=agora,
                )).inserted_primary_key[0]
    if conta_id is not None:
        connection.execute(
            usuario.update().where(usuario.c.id == conta_id).values(senha_hash=nova, updated_at=agora))
        target.usuario_id = conta_id
        target.senha_local = None


class Comportamento(database.Model):
    __tablename__ = "sigdp_comportamento"
    id = database.Column(database.Integer, primary_key=True)
    conduta = database.Column(database.String(40))
    militar = database.relationship('Militar', backref='comportamento_militar')


class Punicao(database.Model):
    __tablename__ = "sigdp_punicao"
    id = database.Column(database.Integer, primary_key=True)
    sancao = database.Column(database.String(30))
    militar = database.relationship('Militar', backref='punicao_militar')


class FuncaoGratificada(database.Model):
    __tablename__ = "sigdp_funcao_gratificada"
    id = database.Column(database.Integer, primary_key=True)
    gratificacao = database.Column(database.String(40))
    militar = database.relationship('Militar', backref='gratificacao_militar')


class GC(database.Model):
    __tablename__ = "sigdp_gc"
    id = database.Column(database.Integer, primary_key=True)
    # Ex: "ESPEC.", "MESTRE", "DOUT."
    descricao = database.Column(database.String(20))

    militares = database.relationship("Militar", back_populates="gc")


# ---------------------------------------------------------------------------
# MILITAR = FICHA DO SIGA
#
# Desde a unificação o SIGDP não tem cadastro próprio de militar: o SIGA é a
# fonte. O model `Militar` abaixo continua com os MESMOS atributos de antes
# (nome_completo, posto_grad_id, celular...), mas lê e grava em três tabelas
# do banco do SIGA:
#   - servidor_publico : dados pessoais, documentos, CPF, contato, formação,
#                        estado civil, inclusão, naturalidade, dados físicos, ativo
#   - militar          : nome de guerra, posto, quadro, localidade, especialidade
#   - sigdp_militar    : só o que é do SIGDP (cursos e BGs em texto, antiguidade,
#                        situação operacional do SIGDP, tatuagem, controle da
#                        atualização cadastral...)
# Os cadastros de apoio (localidade, especialidade, modalidade, motivo, destino)
# são as tabelas do SIGA. Ver unificacao/migrar_002_modelo_siga.py no SIGA.
# ---------------------------------------------------------------------------


class _CpfComMascara(TypeDecorator):
    """No SIGA o CPF é só números; o SIGDP sempre trabalhou com máscara.
    Grava só os números e devolve com máscara (comparações e LIKE também)."""
    impl = database.String(11)
    cache_ok = True

    def process_bind_param(self, valor, dialect):
        if valor is None:
            return None
        texto = re.sub(r"[.\-/\s]", "", str(valor))
        if texto.isdigit() and 9 <= len(texto) <= 11:
            texto = texto.zfill(11)
        return texto or None

    def process_result_value(self, valor, dialect):
        if valor and len(valor) == 11 and valor.isdigit():
            return f"{valor[:3]}.{valor[3:6]}.{valor[6:9]}-{valor[9:]}"
        return valor


class _SimNao(TypeDecorator):
    """SIGDP: booleano; SIGA: 'Sim'/'Não'."""
    impl = database.String(50)
    cache_ok = True

    def process_bind_param(self, valor, dialect):
        if valor is None:
            return None
        if isinstance(valor, str):
            return "Sim" if valor.strip().lower() in ("sim", "s", "1", "true", "on") else "Não"
        return "Sim" if valor else "Não"

    def process_result_value(self, valor, dialect):
        if valor is None:
            return None
        return str(valor).strip().lower() in ("sim", "s", "1", "true")


class _NumeroComoTexto(TypeDecorator):
    """SIGDP: texto (ex.: '57'); SIGA: número. Texto que não é número vira vazio."""
    impl = database.Float
    cache_ok = True

    def __init__(self, inteiro=False, *a, **kw):
        super().__init__(*a, **kw)
        self.inteiro = inteiro

    def process_bind_param(self, valor, dialect):
        if valor is None or str(valor).strip() == "":
            return None
        try:
            numero = float(str(valor).strip().replace(",", "."))
        except ValueError:
            return None
        return int(round(numero)) if self.inteiro else numero

    def process_result_value(self, valor, dialect):
        if valor is None:
            return None
        numero = float(valor)
        return str(int(numero)) if numero.is_integer() else str(numero)


ESTADOS_CIVIS = {
    1: "SOLTEIRO (A)", 2: "CASADO (A)", 3: "DIVORCIADO (A)", 4: "VIÚVO (A)",
    5: "UNIÃO ESTÁVEL", 6: "SEPARAÇÃO JUDICIAL/DESQUITADO",
}
_ESTADO_CIVIL_ID = {v: k for k, v in ESTADOS_CIVIS.items()}


class _EstadoCivilPorId(TypeDecorator):
    """SIGDP: id de sigdp_estado_civil; SIGA: texto por extenso."""
    impl = database.String(50)
    cache_ok = True

    def process_bind_param(self, valor, dialect):
        if valor in (None, ""):
            return None
        try:
            return ESTADOS_CIVIS.get(int(valor))
        except (TypeError, ValueError):
            return str(valor)

    def process_result_value(self, valor, dialect):
        if valor is None:
            return None
        return _ESTADO_CIVIL_ID.get(valor.strip().upper())

_SIGA_FUNCAO_PADRAO = int(os.environ.get("SIGA_FUNCAO_SERVIDOR_PADRAO", "25"))
_SIGA_TIPO_MILITAR = 1
_SIGA_TIPO_CIVIL = 2

servidor_publico_siga = database.Table(
    "servidor_publico", database.metadata,
    database.Column("id", database.Integer, primary_key=True),
    database.Column("tipo_servidor_id", database.Integer, nullable=False, default=_SIGA_TIPO_MILITAR),
    database.Column("funcao_servidor_id", database.Integer, nullable=False, default=_SIGA_FUNCAO_PADRAO),
    database.Column("nome", database.String(100), key="nome_completo", nullable=False),
    database.Column("cpf", _CpfComMascara()),
    database.Column("rg", database.String(20)),
    database.Column("nome_pai", database.String(100)),
    database.Column("nome_mae", database.String(100)),
    database.Column("matricula", database.String(20)),
    database.Column("pispasep", database.String(20), key="pis_pasep"),
    database.Column("num_titulo_eleitor", database.String(20)),
    database.Column("digito_titulo_eleitor", database.String(2)),
    database.Column("zona", database.String(10)),
    database.Column("sexo", database.String(15)),
    database.Column("raca", database.String(50)),
    database.Column("data_nascimento", database.Date),
    database.Column("grau_instrucao", database.String(100)),
    database.Column("graduacao", database.Text),
    database.Column("pos_graduacao", database.Text),
    database.Column("mestrado", database.Text),
    database.Column("doutorado", database.Text),
    database.Column("logradouro", database.String(100), key="endereco"),
    database.Column("complemento", database.String(100)),
    database.Column("cidade", database.String(50)),
    database.Column("estado", database.String(50)),
    database.Column("cep", database.String(10)),
    database.Column("telefone_celular", database.String(20), key="celular"),
    database.Column("email", database.String(100)),
    database.Column("ativo", database.Boolean, key="ativo_siga", nullable=False, default=True),
    # Lotação principal (OBM) da ficha no SIGA. Por enquanto a OBM mais
    # atualizada é a do SIGDP (MilitarObmFuncao tipo 1, em /militares): a
    # troca feita lá grava aqui também (hook de movimentação no fim deste
    # arquivo) e as contas seguem o /militares (src/services/sync_obm_contas.py).
    # Sem ForeignKey
    # aqui de propósito: uma segunda FK servidor_publico -> obm deixaria
    # ambíguos os relacionamentos Militar <-> Obm que dependem da FK implícita.
    database.Column("obm_id", database.Integer, key="obm_lotacao_id"),
    database.Column("data_inativacao", database.DateTime, key="inativado_em"),
    database.Column("motivo_inativacao", database.String(200)),
    database.Column("data_inclusao", database.DateTime, key="data_inclusao_siga", nullable=False,
                    default=now_manaus_naive),
    database.Column("data_efetivo_servico", database.Date, key="efetivo_servico"),
    database.Column("estado_civil", _EstadoCivilPorId()),
    database.Column("cidade_nascimento", database.String(120), key="local_nascimento"),
    database.Column("altura", database.Numeric(4, 2)),
    database.Column("cor_olhos", database.String(50)),
    database.Column("cabelo", database.String(50), key="cor_cabelos"),
    database.Column("bigode", _SimNao()),
    database.Column("medida_cabeça", _NumeroComoTexto(), key="medida_cabeca"),
    database.Column("num_sapato", database.String(10), key="numero_sapato"),
    database.Column("calca", _NumeroComoTexto(inteiro=True), key="medida_calca"),
    database.Column("camisa", database.String(20), key="medida_camisa"),
    database.Column("tipo_sanguineo", database.String(10)),
    database.Column("sinais_particulares", database.String(255)),
    database.Column("created_at", database.DateTime, key="criado_em_siga", nullable=False,
                    default=now_manaus_naive),
    database.Column("updated_at", database.DateTime, key="atualizado_em_siga", nullable=False,
                    default=now_manaus_naive, onupdate=now_manaus_naive),
)

militar_siga = database.Table(
    "militar", database.metadata,
    database.Column("id", database.Integer, database.ForeignKey("servidor_publico.id"), primary_key=True),
    database.Column("nome_guerra", database.String(100)),
    database.Column("posto_graduacao_id", database.Integer, database.ForeignKey("posto_graduacao.id"),
                    key="posto_grad_id"),
    database.Column("quadro_id", database.Integer, database.ForeignKey("quadro.id")),
    database.Column("localidade_id", database.Integer, database.ForeignKey("localidade.id")),
    database.Column("especialidade_id", database.Integer, database.ForeignKey("especialidade.id")),
    database.Column("situacao", database.String(20), key="situacao_siga", nullable=False, default="PRONTO"),
)

militar_sigdp = database.Table(
    "sigdp_militar", database.metadata,
    database.Column("id", database.Integer, database.ForeignKey("servidor_publico.id"), primary_key=True),
    database.Column("secao", database.String(5)),
    database.Column("antiguidade", database.String(50)),
    database.Column("completa_25_inclusao", database.Date),
    database.Column("completa_30_inclusao", database.Date),
    database.Column("punicao_id", database.Integer, database.ForeignKey("sigdp_punicao.id")),
    database.Column("comportamento_id", database.Integer, database.ForeignKey("sigdp_comportamento.id")),
    database.Column("completa_25_anos_sv", database.Date),
    database.Column("completa_30_anos_sv", database.Date),
    database.Column("anos", database.Integer),
    database.Column("meses", database.Integer),
    database.Column("dias", database.Integer),
    database.Column("total_dias", database.Integer),
    database.Column("idade_reserva_grad", database.Integer),
    database.Column("situacao", database.String(30)),
    database.Column("modalidade_id", database.Integer, database.ForeignKey("modalidade.id")),
    database.Column("motivo_id", database.Integer, database.ForeignKey("motivo.id")),
    database.Column("destino_id", database.Integer, database.ForeignKey("destino.id")),
    database.Column("inicio_periodo", database.Date),
    database.Column("fim_periodo", database.Date),
    database.Column("ltip_afastamento_cargo_eletivo", database.String(5)),
    database.Column("periodo_ltip", database.String(120)),
    database.Column("total_ltip", database.String(120)),
    database.Column("completa_25_anos_ltip", database.String(120)),
    database.Column("completa_30_anos_ltip", database.String(120)),
    database.Column("cursos", database.String(255)),
    database.Column("cursos_civis", database.String(255)),
    *[database.Column(c, database.String(120)) for c in (
        "cfsd", "cfc", "cfs", "cas", "choa", "cfo", "cbo", "cao", "csbm", "inclusao_bg",
        "soldado_tres", "soldado_dois", "soldado_um", "cabo", "terceiro_sgt", "segundo_sgt",
        "primeiro_sgt", "subtenente", "segundo_tenente", "primeiro_tenente", "cap", "maj", "tc", "cel")],
    database.Column("alteracao_nome_guerra", database.String(50)),
    database.Column("gc_id", database.Integer, database.ForeignKey("sigdp_gc.id")),
    database.Column("usuario_id", database.Integer, database.ForeignKey("sigdp_user.id")),
    database.Column("data_criacao", database.DateTime, default=datetime.utcnow),
    database.Column("ip_address", database.String(45)),
    database.Column("funcao_gratificada_id", database.Integer, database.ForeignKey("sigdp_funcao_gratificada.id")),
    database.Column("modalidade2_id", database.Integer, database.ForeignKey("modalidade.id")),
    database.Column("motivo2_id", database.Integer, database.ForeignKey("motivo.id")),
    database.Column("inicio_modalidade2", database.Date),
    database.Column("fim_modalidade2", database.Date),
    database.Column("inativado_por_id", database.Integer, database.ForeignKey("sigdp_user.id")),
    database.Column("tatuagem", database.Boolean, default=False),
    database.Column("local_tatuagem", database.String(255)),
    database.Column("atualizacao_cadastral_em", database.DateTime, default=now_manaus_naive,
                    onupdate=now_manaus_naive),
    database.Column("cadastro_atualizado", database.Boolean, default=False),
)

_militar_join = servidor_publico_siga.join(
    militar_sigdp, servidor_publico_siga.c.id == militar_sigdp.c.id
).outerjoin(militar_siga, servidor_publico_siga.c.id == militar_siga.c.id)


class Militar(database.Model):
    __table__ = _militar_join
    __mapper_args__ = {"primary_key": [servidor_publico_siga.c.id]}

    id = column_property(servidor_publico_siga.c.id, militar_sigdp.c.id, militar_siga.c.id)
    # `situacao` (texto livre do SIGDP) fica no sigdp_militar; a do SIGA
    # (PRONTO/AGREGADO...) é mantida pelo SIGA e só é lida aqui.
    situacao = militar_sigdp.c.situacao
    situacao_siga = militar_siga.c.situacao_siga

    @hybrid_property
    def inativo(self):
        return not self.ativo_siga if self.ativo_siga is not None else False

    @inativo.setter
    def inativo(self, valor):
        self.ativo_siga = not bool(valor)

    @inativo.expression
    def inativo(cls):
        return _sa_not(servidor_publico_siga.c.ativo_siga)

    @hybrid_property
    def inclusao(self):
        valor = self.data_inclusao_siga
        return valor.date() if hasattr(valor, "date") else valor

    @inclusao.setter
    def inclusao(self, valor):
        if valor:  # vazio não apaga a data de inclusão do SIGA (é obrigatória lá)
            self.data_inclusao_siga = datetime.combine(valor, datetime.min.time()) \
                if not isinstance(valor, datetime) else valor

    @inclusao.expression
    def inclusao(cls):
        return func.date(servidor_publico_siga.c.data_inclusao_siga)

    @property
    def cpf_siga(self):
        """Compatibilidade: o CPF só com números."""
        return re.sub(r"\D", "", self.cpf or "") or None

    @property
    def eh_civil(self):
        return self.tipo_servidor_id == _SIGA_TIPO_CIVIL

    # ---- relationships
    publicacoes_bg = database.relationship(
        'PublicacaoBg', backref='militar_pub', lazy=True)
    obm_funcoes = database.relationship(
        'MilitarObmFuncao', back_populates='militar', lazy=True)
    posto_grad = database.relationship(
        'PostoGrad', foreign_keys=[militar_siga.c.posto_grad_id])
    gc = database.relationship("GC", back_populates="militares")

    quadro = database.relationship('Quadro', foreign_keys=[militar_siga.c.quadro_id])
    especialidade = database.relationship(
        'Especialidade', backref='militares', foreign_keys=[militar_siga.c.especialidade_id])
    localidade = database.relationship(
        'Localidade', backref='militares_loc', foreign_keys=[militar_siga.c.localidade_id])
    modalidade = database.relationship(
        "Modalidade",
        foreign_keys=[militar_sigdp.c.modalidade_id],
        back_populates="militares"
    )

    motivo = database.relationship(
        "Motivo",
        foreign_keys=[militar_sigdp.c.motivo_id],
        back_populates="militares"
    )

    pafs = database.relationship(
        'Paf', backref='militar', cascade="all, delete-orphan")
    viaturas = database.relationship(
        "ViaturaMilitar", back_populates="militar")

    destino = database.relationship('Destino', foreign_keys=[militar_sigdp.c.destino_id])

    modalidade2 = database.relationship(
        "Modalidade",
        foreign_keys=[militar_sigdp.c.modalidade2_id],
        back_populates="militares_modalidade2"
    )

    motivo2 = database.relationship(
        "Motivo",
        foreign_keys=[militar_sigdp.c.motivo2_id],
        back_populates="militares_motivo2"
    )

    cursos_especializacao = database.relationship(
        "MilitarCurso",
        back_populates="militar",
        cascade="all, delete-orphan",
        lazy="selectin"
    )


@listens_for(Militar, "before_delete")
def militar_nao_se_apaga(mapper, connection, target):
    raise RuntimeError(
        "Militar não é excluído no banco unificado: inative a ficha no SIGA.")


class MilitarObmFuncao(database.Model):
    __tablename__ = 'sigdp_militar_obm_funcao'

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    obm_id = database.Column(database.Integer, database.ForeignKey('obm.id'))
    funcao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_funcao.id'))
    tipo = database.Column(database.Integer)
    data_criacao = database.Column(database.DateTime, default=now_manaus_naive)
    data_fim = database.Column(database.DateTime)

    militar = database.relationship('Militar', back_populates='obm_funcoes')
    obm = database.relationship('Obm', back_populates='militares_obms')
    funcao = database.relationship(
        'Funcao', back_populates='militares_funcoes')


class Meses(database.Model):
    __tablename__ = 'sigdp_meses'

    id = database.Column(database.Integer, primary_key=True)
    mes = database.Column(database.String(50))


class Paf(database.Model):
    __tablename__ = 'sigdp_paf'

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=True)
    ano_referencia = database.Column(
        database.Integer, nullable=False, default=lambda: datetime.now().year)
    mes_usufruto = database.Column(database.String(50))
    qtd_dias_primeiro_periodo = database.Column(database.Integer)
    primeiro_periodo_ferias = database.Column(database.Date)
    fim_primeiro_periodo = database.Column(database.Date)
    qtd_dias_segundo_periodo = database.Column(database.Integer)
    segundo_periodo_ferias = database.Column(database.Date)
    fim_segundo_periodo = database.Column(database.Date)
    qtd_dias_terceiro_periodo = database.Column(database.Integer)
    terceiro_periodo_ferias = database.Column(database.Date)
    fim_terceiro_periodo = database.Column(database.Date)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    # NOVA COLUNA AQUI 👇
    excecao_virada_ano = database.Column(database.Boolean, default=False)

    data_alteracao = database.Column(
        database.DateTime, default=now_manaus_naive, onupdate=now_manaus_naive
    )

    usuario = database.relationship('User', foreign_keys=[usuario_id])


class Categoria(database.Model):
    __tablename__ = 'sigdp_categoria'

    id = database.Column(database.Integer, primary_key=True)
    sigla = database.Column(database.String(50))


class Motoristas(database.Model):
    __tablename__ = 'sigdp_motoristas'

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=True)
    categoria_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_categoria.id'), nullable=True)
    siged = database.Column(database.String(200))
    boletim_geral = database.Column(database.String(200))
    created = database.Column(database.DateTime, default=now_manaus_naive)
    modified = database.Column(database.DateTime, onupdate=now_manaus_naive)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    vencimento_cnh = database.Column(database.Date)
    cnh_imagem = database.Column(database.String(255))
    desclassificar = database.Column(database.String(30))
    desclassificar_por = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    desclassificar_em = database.Column(database.DateTime)

    # Relacionamentos
    militar = database.relationship('Militar', backref='motoristas', lazy=True)
    categoria = database.relationship(
        'Categoria', backref='motorista_categoria', lazy=True)
    usuario = database.relationship('User', foreign_keys=[usuario_id])
    usuario_desclassificacao = database.relationship(
        'User', foreign_keys=[desclassificar_por])


class Viaturas(database.Model):
    __tablename__ = 'sigdp_viaturas'

    id = database.Column(database.Integer, primary_key=True)
    marca_modelo = database.Column(database.String(100))
    placa = database.Column(database.String(20))
    prefixo = database.Column(database.String(20))
    obm_id = database.Column(database.Integer, database.ForeignKey('obm.id'))

    created_at = database.Column(
        database.DateTime,
        default=now_manaus_naive,
        nullable=False
    )

    updated_at = database.Column(
        database.DateTime,
        default=now_manaus_naive,
        onupdate=now_manaus_naive,
        nullable=False
    )

    obm = database.relationship("Obm", backref="viaturas_obm")
    militares = database.relationship(
        "ViaturaMilitar",
        back_populates="viatura",
        cascade="all, delete-orphan",
        lazy="selectin"
    )


class ViaturaMilitar(database.Model):
    __tablename__ = 'sigdp_viatura_militar'

    id = database.Column(database.Integer, primary_key=True)
    viatura_id = database.Column(database.Integer, database.ForeignKey(
        'sigdp_viaturas.id', ondelete="CASCADE"), nullable=False)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        'servidor_publico.id', ondelete="CASCADE"), nullable=False)
    created_at = database.Column(database.DateTime, default=now_manaus_naive)

    viatura = database.relationship("Viaturas", back_populates="militares")
    militar = database.relationship("Militar", back_populates="viaturas")

    __table_args__ = (
        database.UniqueConstraint('viatura_id', 'militar_id',
                                  name='uq_viatura_militar'),
    )


class TabelaVencimento(database.Model):
    __tablename__ = "sigdp_tabela_vencimento"

    id = database.Column(database.Integer, primary_key=True)
    nome = database.Column(database.String(100))
    lei = database.Column(database.String(100))
    data_inicio = database.Column(database.Date)
    data_fim = database.Column(database.Date)

    valores = database.relationship(
        'ValorDetalhadoPostoGrad', back_populates='tabela', lazy=True)


class ValorDetalhadoPostoGrad(database.Model):
    __tablename__ = "sigdp_valor_detalhado_posto_grad"

    id = database.Column(database.Integer, primary_key=True)
    tabela_id = database.Column(database.Integer, database.ForeignKey(
        'sigdp_tabela_vencimento.id'))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))

    # VENCIMENTOS
    soldo = database.Column(database.Numeric(10, 2))
    grat_tropa = database.Column(database.Numeric(10, 2))
    gams = database.Column(database.Numeric(10, 2))
    valor_bruto = database.Column(database.Numeric(10, 2))

    # CURSO
    curso_25 = database.Column(database.Numeric(10, 2))
    curso_30 = database.Column(database.Numeric(10, 2))
    curso_35 = database.Column(database.Numeric(10, 2))

    # VALOR BRUTO + CURSO
    bruto_esp = database.Column(database.Numeric(10, 2))
    bruto_mestre = database.Column(database.Numeric(10, 2))
    bruto_dout = database.Column(database.Numeric(10, 2))

    # FG
    fg_1 = database.Column(database.Numeric(10, 2))
    fg_2 = database.Column(database.Numeric(10, 2))
    fg_3 = database.Column(database.Numeric(10, 2))
    fg_4 = database.Column(database.Numeric(10, 2))

    aux_moradia = database.Column(database.Numeric(10, 2))
    etapas_capital = database.Column(database.String(20))
    etapas_interior = database.Column(database.String(20))
    seg_hora = database.Column(database.Numeric(10, 2))

    # GRATS TÉCNICAS
    motorista_a = database.Column(database.Numeric(10, 2))
    motorista_b = database.Column(database.Numeric(10, 2))
    motorista_ab = database.Column(database.Numeric(10, 2))
    motorista_cde = database.Column(database.Numeric(10, 2))
    tecnico_raiox = database.Column(database.Numeric(10, 2))
    tecnico_lab = database.Column(database.Numeric(10, 2))
    mecanico = database.Column(database.Numeric(10, 2))
    fluvial = database.Column(database.Numeric(10, 2))
    explosivista = database.Column(database.Numeric(10, 2))
    coe = database.Column(database.Numeric(10, 2))
    tripulante = database.Column(database.Numeric(10, 2))
    piloto = database.Column(database.Numeric(10, 2))
    aviacao = database.Column(database.Numeric(10, 2))
    mergulhador = database.Column(database.Numeric(10, 2))

    tabela = database.relationship(
        "TabelaVencimento", back_populates="valores")
    posto_grad = database.relationship("PostoGrad")


@listens_for(MilitaresADisposicao, 'before_insert')
def receive_before_insert(mapper, connection, target):
    target.atualizar_status()


@listens_for(MilitaresADisposicao, 'before_update')
def receive_before_update(mapper, connection, target):
    target.atualizar_status()


class Convocacao(database.Model):
    __tablename__ = "sigdp_convocacao"
    id = database.Column(database.Integer, primary_key=True)
    data = database.Column(database.Date)
    convocados = database.Column(database.Integer)
    faltaram = database.Column(database.Integer)
    desistiram = database.Column(database.Integer)
    vagas_abertas = database.Column(database.Integer)
    created_at = database.Column(database.DateTime, default=datetime.utcnow)
    semana = database.Column(database.String)


class NomeConvocado(database.Model):
    __tablename__ = "sigdp_nome_convocado"
    id = database.Column(database.Integer, primary_key=True)
    nome = database.Column(database.String(100))
    inscricao = database.Column(database.String(50))
    classificacao = database.Column(database.String(50))
    nota_final = database.Column(database.String(50))


class SituacaoConvocacao(database.Model):
    __tablename__ = "sigdp_situacao_convocacao"
    id = database.Column(database.Integer, primary_key=True)
    situacao = database.Column(database.String(50))


class ControleConvocacao(database.Model):
    __tablename__ = "sigdp_controle_convocacao"
    id = database.Column(database.Integer, primary_key=True)
    classificacao = database.Column(database.String(50))
    inscricao = database.Column(database.String(50))
    nome = database.Column(database.String(100))
    nota_final = database.Column(database.String(50))
    ordem_de_convocacao = database.Column(database.String(50))
    apresentou = database.Column(
        database.Boolean, default=False)
    situacao_convocacao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_situacao_convocacao.id'))
    matricula = database.Column(
        database.Boolean, default=False)
    numero_da_matricula_doe = database.Column(
        database.String(50))
    bg_matricula_doe = database.Column(database.String(50))
    portaria_convocacao = database.Column(database.String(50))
    bg_portaria_convocacao = database.Column(
        database.String(50))
    doe_portaria_convocacao = database.Column(
        database.String(50))
    notificacao_pessoal = database.Column(
        database.Boolean, default=False)
    termo_desistencia = database.Column(
        database.Boolean, default=False)
    siged_desistencia = database.Column(database.String(50))
    data_criacao = database.Column(
        database.DateTime, default=datetime.utcnow)

    situacao = database.relationship(
        'SituacaoConvocacao', backref='convocados')


class FichaAlunos(database.Model):
    __tablename__ = 'sigdp_ficha_alunos'

    id = database.Column(database.Integer, primary_key=True)
    nome_completo = database.Column(database.String(100), nullable=False)
    nome_guerra = database.Column(
        database.String(100))  # removido nullable=False
    idade_atual = database.Column(database.Integer)
    cpf = database.Column(database.String(14))
    rg = database.Column(database.String(14))
    matricula = database.Column(database.String(11), unique=True)
    estado_civil = database.Column(database.String(20))
    nome_pai = database.Column(database.String(100))
    nome_mae = database.Column(database.String(100))
    pelotao = database.Column(database.String(100))
    email = database.Column(database.String(100))
    telefone = database.Column(database.String(15))
    telefone_emergencia = database.Column(database.String(15))
    rua = database.Column(database.String(200))
    bairro = database.Column(database.String(200))
    complemento = database.Column(database.String(200))
    caso_aluno_nao_resida_em_manaus = database.Column(database.String(200))
    estado = database.Column(database.String(100))
    formacao_academica = database.Column(database.String(200))
    tipo_sanguineo = database.Column(database.String(10))
    categoria_cnh = database.Column(database.String(20))
    classificacao_final_concurso = database.Column(database.String(50))
    nota_comportamento = database.Column(database.Float, default=5.0)
    comportamento = database.Column(database.String(20), default="Bom")
    ativo = database.Column(database.Boolean, default=True)
    foto = database.Column(database.String(200))


def __repr__(self):
    return f'<FichaAluno {self.nome_completo}>'


class AlunoInativo(database.Model):
    __tablename__ = 'sigdp_alunos_inativos'

    id = database.Column(database.Integer, primary_key=True)
    ficha_aluno_id = database.Column(database.Integer, database.ForeignKey(
        'sigdp_ficha_alunos.id'), nullable=False, unique=True)
    motivo_saida = database.Column(database.String(200), nullable=False)
    data_saida = database.Column(database.Date, nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    ficha_aluno = database.relationship(
        'FichaAlunos', backref=database.backref('inativo', uselist=False))

    def __repr__(self):
        return f'<AlunoInativo {self.ficha_aluno.nome_completo}>'


def now_manaus():
    return datetime.now(pytz.timezone('America/Manaus'))


def now_utc():
    return datetime.now(timezone.utc)


class LtsAlunos(database.Model):
    __tablename__ = 'sigdp_lts_alunos'

    id = database.Column(database.Integer, primary_key=True)
    ficha_aluno_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_ficha_alunos.id'), nullable=False)
    boletim_interno = database.Column(database.String(50), nullable=False)
    data_inicio = database.Column(database.Date, nullable=False)
    data_fim = database.Column(database.Date, nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    data_criacao = database.Column(database.DateTime, default=now_manaus)

    ficha_aluno = database.relationship('FichaAlunos', backref='licencas_lts')
    usuario = database.relationship('User', backref='lts_adicionadas')

    def __repr__(self):
        return f'<LTS {self.boletim_interno} - {self.ficha_aluno.nome_completo}>'


class RestricaoAluno(database.Model):
    __tablename__ = 'sigdp_restricoes_alunos'

    id = database.Column(database.Integer, primary_key=True)
    ficha_aluno_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_ficha_alunos.id'), nullable=False)
    descricao = database.Column(database.Text, nullable=False)
    data_inicio = database.Column(database.Date, nullable=False)
    data_fim = database.Column(database.Date, nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_criacao = database.Column(database.DateTime, default=now_manaus)

    ficha_aluno = database.relationship('FichaAlunos', backref='restricoes')
    usuario = database.relationship('User', backref='restricoes_registradas')

    def __repr__(self):
        return f'<Restrição {self.ficha_aluno.nome_completo} - {self.data_inicio} a {self.data_fim}>'


class MilitaresInativos(database.Model):
    __tablename__ = 'sigdp_militares_inativos'

    id = database.Column(database.Integer, primary_key=True)
    nome_completo = database.Column(database.String(100), nullable=False)
    nome_guerra = database.Column(database.String(100))
    estado_civil_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_estado_civil.id'))
    nome_pai = database.Column(database.String(100))
    nome_mae = database.Column(database.String(100))
    matricula = database.Column(database.String(50))
    rg = database.Column(database.String(14))
    cpf = database.Column(database.String(14))
    pis_pasep = database.Column(database.String(50))
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'))
    quadro_id = database.Column(
        database.Integer, database.ForeignKey('quadro.id'))
    sexo = database.Column(database.String(10))
    data_nascimento = database.Column(database.Date)
    idade_atual = database.Column(database.Integer)
    endereco = database.Column(database.String(200))
    complemento = database.Column(database.String(200))
    cidade = database.Column(database.String(100))
    estado = database.Column(database.String(100))
    cep = database.Column(database.String(20))
    celular = database.Column(database.String(15))
    email = database.Column(database.String(100))
    modalidade = database.Column(database.String(50))
    doe = database.Column(database.String(50))

    posto_grad = database.relationship(
        'PostoGrad', foreign_keys=[posto_grad_id])
    quadro = database.relationship('Quadro', foreign_keys=[quadro_id])

    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_criacao = database.Column(database.DateTime, default=datetime.utcnow)
    ip_address = database.Column(database.String(45))


class TokenVerificacao(database.Model):
    __tablename__ = 'sigdp_token_verificacao'
    id = database.Column(database.Integer, primary_key=True)
    cpf = database.Column(database.String(50), nullable=False)
    token = database.Column(database.String(100), nullable=False)
    criado_em = database.Column(database.DateTime, default=datetime.utcnow)
    usado = database.Column(database.Boolean, default=False)


class SegundoVinculo(database.Model):
    __tablename__ = "sigdp_segundo_vinculo"
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'))
    possui_vinculo = database.Column(database.Boolean, default=False)
    quantidade_vinculos = database.Column(database.Integer)
    descricao_vinculo = database.Column(database.String(255))
    horario_inicio = database.Column(database.Time)
    horario_fim = database.Column(database.Time)
    data_registro = database.Column(database.DateTime, default=datetime.utcnow)

    militar = database.relationship('Militar', backref='segundo_vinculo')


class RecompensaAluno(database.Model):
    __tablename__ = 'sigdp_recompensas_alunos'

    id = database.Column(database.Integer, primary_key=True)
    ficha_aluno_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_ficha_alunos.id'), nullable=False)
    natureza = database.Column(database.String(200), nullable=False)
    autoridade = database.Column(database.String(200), nullable=False)
    boletim = database.Column(database.String(50), nullable=False)
    discriminacao = database.Column(database.Text, nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_criacao = database.Column(database.DateTime, default=now_manaus)

    ficha_aluno = database.relationship('FichaAlunos', backref='recompensas')
    usuario = database.relationship('User', backref='recompensas_registradas')


class SancaoAluno(database.Model):
    __tablename__ = 'sigdp_sancoes_alunos'

    id = database.Column(database.Integer, primary_key=True)
    ficha_aluno_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_ficha_alunos.id'), nullable=False)
    natureza = database.Column(database.String(200), nullable=False)
    numero_dias = database.Column(database.Integer, nullable=False)
    boletim = database.Column(database.String(50), nullable=False)
    data_inicio = database.Column(database.Date, nullable=False)
    data_fim = database.Column(database.Date, nullable=False)
    discriminacao = database.Column(database.Text, nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_criacao = database.Column(database.DateTime, default=now_manaus)

    ficha_aluno = database.relationship('FichaAlunos', backref='sancoes')
    usuario = database.relationship('User', backref='sancoes_registradas')


class DeclaracaoAcumulo(database.Model):
    __tablename__ = "sigdp_declaracao_acumulo"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    ano_referencia = database.Column(database.Integer, nullable=False)

    tipo = database.Column(database.Enum(
        'positiva', 'negativa', name='tipo_declaracao'), nullable=False)

    meio_entrega = database.Column(
        database.Enum('digital', 'presencial', name='meio_entrega'),
        nullable=False, default='digital'
    )

    # tz-aware + default no banco
    data_entrega = database.Column(database.DateTime(timezone=True),
                                   nullable=False, server_default=func.now())

    status = database.Column(
        database.Enum('pendente', 'validado', 'inconforme',
                      name='status_declaracao'),
        nullable=False, default='pendente'
    )

    recebido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    recebido_em = database.Column(
        database.DateTime(timezone=True), nullable=True)

    # MODELO assinado pelo militar
    arquivo_declaracao = database.Column(database.String(255))

    # Arquivo do órgão (quando tipo='positiva')
    arquivo_declaracao_orgao = database.Column(database.String(255))

    observacoes = database.Column(database.Text)

    created_at = database.Column(database.DateTime(timezone=True),
                                 nullable=False, server_default=func.now())
    updated_at = database.Column(database.DateTime(timezone=True),
                                 onupdate=func.now())

    militar = database.relationship('Militar', backref='declaracoes_acumulo')
    recebido_por = database.relationship('User')

    __table_args__ = (
        database.UniqueConstraint(
            'militar_id', 'ano_referencia', name='uq_declaracao_militar_ano'),
    )


class VinculoExterno(database.Model):
    __tablename__ = "sigdp_vinculo_externo"

    id = database.Column(database.Integer, primary_key=True)
    declaracao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_declaracao_acumulo.id'), nullable=False)

    empregador_nome = database.Column(database.String(150), nullable=False)

    # ESFERA do órgão público
    empregador_tipo = database.Column(
        database.Enum('municipal', 'estadual',
                      'federal', name='esfera_publica'),
        nullable=False
    )

    licenca = database.Column(database.Enum('sim', 'não', name='licenca'))

    # CNPJ (14) ou CPF (11) — salvo limpo
    empregador_doc = database.Column(database.String(18), nullable=False)

    # natureza sempre efetivo
    natureza_vinculo = database.Column(
        database.Enum('efetivo', name='natureza_vinculo_efetivo'),
        nullable=False, server_default='efetivo'
    )

    cargo_funcao = database.Column(database.String(120), nullable=False)
    jornada_trabalho = database.Column(
        database.Enum('escala', 'expediente', name='jornada_trabalho'),
        nullable=False
    )
    carga_horaria_semanal = database.Column(database.Integer, nullable=False)
    horario_inicio = database.Column(
        database.Time, nullable=False)  # horário local, sem tz
    horario_fim = database.Column(database.Time, nullable=False)     # idem
    data_inicio = database.Column(
        database.Date, nullable=False)     # data local

    compatibilidade_horaria = database.Column(database.Boolean, default=None)
    conflito_descricao = database.Column(database.Text)

    # corrigido: eram variáveis, agora são colunas
    created_at = database.Column(database.DateTime(timezone=True),
                                 nullable=False, server_default=func.now())
    updated_at = database.Column(database.DateTime(timezone=True),
                                 onupdate=func.now())

    declaracao = database.relationship('DeclaracaoAcumulo', backref='vinculos')

    __table_args__ = (
        CheckConstraint(
            "(horario_fim > horario_inicio) OR "
            "(jornada_trabalho = 'escala' AND horario_fim <= horario_inicio)",
            name='chk_horario_intervalo'
        ),
    )


class AuditoriaDeclaracao(database.Model):
    __tablename__ = "sigdp_auditoria_declaracao"

    id = database.Column(database.Integer, primary_key=True)
    declaracao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_declaracao_acumulo.id'), nullable=False)

    de_status = database.Column(database.String(20))
    para_status = database.Column(database.String(20), nullable=False)
    motivo = database.Column(database.Text)

    alterado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    data_alteracao = database.Column(database.DateTime(timezone=True),
                                     nullable=False, server_default=func.now())

    declaracao = database.relationship(
        'DeclaracaoAcumulo', backref='auditorias')
    alterado_por = database.relationship('User')


class DraftDeclaracaoAcumulo(database.Model):
    __tablename__ = "sigdp_draft_declaracao_acumulo"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id', ondelete="CASCADE"), nullable=False)
    ano_referencia = database.Column(database.Integer, nullable=False)

    payload = database.Column(database.JSON, nullable=False, default=dict)

    created_at = database.Column(database.DateTime(timezone=True),
                                 nullable=False, server_default=func.now())
    updated_at = database.Column(database.DateTime(timezone=True),
                                 nullable=False, server_default=func.now(), onupdate=func.now())

    militar = database.relationship('Militar')

    __table_args__ = (
        database.UniqueConstraint(
            'militar_id', 'ano_referencia', name='uq_draft_militar_ano'),
    )


class DocumentoMilitar(database.Model):
    __tablename__ = "sigdp_documento_militar"
    id = database.Column(database.Integer, primary_key=True)

    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    destinatario_cpf = database.Column(
        database.String(40), index=True, nullable=False)

    nome_original = database.Column(database.String(255), nullable=False)
    content_type = database.Column(database.String(100), nullable=False)
    tamanho_bytes = database.Column(database.Integer)

    object_key = database.Column(database.String(
        500), nullable=False)  # key no B2 (não é URL)
    criado_em = database.Column(
        database.DateTime(timezone=True),
        server_default=func.now(),   # agora do Postgres (respeita TZ da sessão)
        nullable=False
    )
    baixado_em = database.Column(database.DateTime(timezone=True))

    criado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    observacao = database.Column(database.Text)

    militar = database.relationship('Militar', backref='documentos_enviados')
    criado_por = database.relationship(
        'User', foreign_keys=[criado_por_user_id])


class MilitarElogio(database.Model):
    __tablename__ = "sigdp_militar_elogio"
    id = database.Column(database.Integer, primary_key=True)

    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False, index=True)
    assunto = database.Column(database.String(255), nullable=False)
    publicacao = database.Column(database.String(100), nullable=False)
    observacao = database.Column(database.Text)

    criado_em = database.Column(
        database.DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    criado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    militar = database.relationship('Militar', backref='elogios')
    criado_por = database.relationship(
        'User', foreign_keys=[criado_por_user_id])


class TarefaAtualizacaoCadete(database.Model):
    __tablename__ = "sigdp_tarefa_atualizacao_cadete"

    id = database.Column(database.Integer, primary_key=True)
    cadete_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), index=True, nullable=False)
    cadete_militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        'servidor_publico.id'), index=True, nullable=False)

    # status: PENDENTE, EM_EDICAO, CONCLUIDO
    status = database.Column(database.String(
        20), default="PENDENTE", index=True)
    atualizado_em = database.Column(database.DateTime)
    criado_em = database.Column(database.DateTime, default=datetime.utcnow)

    # (opcional) trava simples anti-duplo acesso
    locked_by_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    locked_at = database.Column(database.DateTime)

    # relacionamentos (opc.)
    cadete_user = database.relationship('User', foreign_keys=[cadete_user_id])
    militar_atribuido = database.relationship(
        'Militar', foreign_keys=[militar_id])

    __table_args__ = (
        database.UniqueConstraint(
            'cadete_user_id', 'militar_id', name='uq_cadete_militar'),
    )


class PafCapacidade(database.Model):
    __tablename__ = "sigdp_paf_capacidade"
    id = database.Column(database.Integer, primary_key=True)
    ano = database.Column(database.Integer, nullable=False)
    mes = database.Column(database.SmallInteger, nullable=False)
    limite = database.Column(database.Integer, nullable=False, default=0)
    created_at = database.Column(database.DateTime(
        timezone=True), server_default=func.now(), nullable=False)
    updated_at = database.Column(database.DateTime(
        timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    __table_args__ = (database.UniqueConstraint(
        'ano', 'mes', name='uq_pafcap_ano_mes'),)


_db_url = os.environ.get("DATABASE_URL", "")
if "mysql" in _db_url:
    MANAUS_NOW = func.now()
else:
    MANAUS_NOW = text("timezone('America/Manaus', now())")


class NovoPaf(database.Model):
    __tablename__ = "sigdp_novo_paf"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    ano_referencia = database.Column(database.Integer, nullable=False)

    opcao_1 = database.Column(database.SmallInteger, nullable=False)
    opcao_2 = database.Column(database.SmallInteger, nullable=False)
    opcao_3 = database.Column(database.SmallInteger, nullable=False)

    # rascunho/enviado/aprovado_chefe/reprovado_chefe/validado_drh/aguardando_drh
    status = database.Column(database.String(
        32), nullable=False, server_default="enviado")
    justificativa = database.Column(database.Text)

    mes_definido = database.Column(database.SmallInteger)  # setado pela DRH

    recebido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    recebido_em = database.Column(database.DateTime(timezone=True))

    aprovado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    aprovado_em = database.Column(database.DateTime(timezone=True))
    validado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    validado_em = database.Column(database.DateTime(timezone=True))

    observacoes = database.Column(database.Text)

    data_entrega = database.Column(
        database.DateTime(timezone=True),
        nullable=False,
        server_default=MANAUS_NOW
    )
    created_at = database.Column(
        database.DateTime(timezone=True),
        nullable=False,
        server_default=MANAUS_NOW
    )
    updated_at = database.Column(
        database.DateTime(timezone=True),
        nullable=False,                          # mantém NOT NULL
        server_default=MANAUS_NOW,               # evita NULL no INSERT
        onupdate=MANAUS_NOW                      # atualiza no UPDATE
    )

    militar = database.relationship('Militar', backref='novo_pafs')

    __table_args__ = (
        database.UniqueConstraint(
            'militar_id', 'ano_referencia', name='uq_paf_militar_ano'),
    )


class Ferias40Dias(database.Model):
    """Quem tem direito a 40 dias de férias (20 + 20, exposição a raio-X).

    Nada é apagado: remover o direito só marca `ativo = False` com quem
    removeu, quando e por quê. Incluir de novo cria outra linha. Assim fica o
    histórico completo. Mantido pelo super usuário em /paf/40-dias."""
    __tablename__ = "sigdp_ferias_40_dias"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False, index=True)
    ativo = database.Column(database.Boolean, nullable=False, default=True, server_default=text("1"))
    motivo = database.Column(database.String(255), nullable=True)
    incluido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    incluido_em = database.Column(database.DateTime, nullable=False, default=now_manaus_naive)
    removido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    removido_em = database.Column(database.DateTime, nullable=True)
    motivo_remocao = database.Column(database.String(255), nullable=True)

    militar = database.relationship('Militar', foreign_keys=[militar_id])
    incluido_por = database.relationship('User', foreign_keys=[incluido_por_user_id])
    removido_por = database.relationship('User', foreign_keys=[removido_por_user_id])


class PafServico(database.Model):
    """Abre/fecha os serviços do PAF de um ano de referência, sem mexer no
    código. Serviços: `pagamento` (escolha dos meses de pagamento),
    `usufruto` (militar envia as datas) e `validacao` (chefia valida).
    Mantido pelo super usuário em /paf/servicos. Sem linha = fechado.
    `fecha_em` (opcional) fecha sozinho na data/hora marcada (horário de Manaus)."""
    __tablename__ = "sigdp_paf_servico"
    __table_args__ = (
        database.UniqueConstraint('ano_referencia', 'servico', name='uq_paf_servico_ano'),
    )

    id = database.Column(database.Integer, primary_key=True)
    ano_referencia = database.Column(database.Integer, nullable=False)
    servico = database.Column(database.String(20), nullable=False)
    aberto = database.Column(database.Boolean, nullable=False, default=False, server_default=text("0"))
    fecha_em = database.Column(database.DateTime, nullable=True)
    atualizado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    atualizado_em = database.Column(database.DateTime, nullable=True)

    atualizado_por = database.relationship('User', foreign_keys=[atualizado_por_user_id])


class PafServicoHistorico(database.Model):
    """Quem abriu/fechou cada serviço do PAF e quando (nada é apagado)."""
    __tablename__ = "sigdp_paf_servico_historico"

    id = database.Column(database.Integer, primary_key=True)
    ano_referencia = database.Column(database.Integer, nullable=False, index=True)
    servico = database.Column(database.String(20), nullable=False)
    acao = database.Column(database.String(20), nullable=False)  # abriu / fechou / prazo
    fecha_em = database.Column(database.DateTime, nullable=True)
    user_id = database.Column(database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    em = database.Column(database.DateTime, nullable=False, default=now_manaus_naive)

    user = database.relationship('User', foreign_keys=[user_id])


class FeriasJanela(database.Model):
    """Dias do mês em que a chefia pode alterar as férias. A linha com
    ano = mes = 0 é o padrão de todo mês; as outras são exceções de um mês só.
    Mantida pelo super usuário em /ferias/janela."""
    __tablename__ = "sigdp_ferias_janela"
    __table_args__ = (
        database.UniqueConstraint('ano', 'mes', name='uq_ferias_janela_mes'),
    )

    id = database.Column(database.Integer, primary_key=True)
    ano = database.Column(database.Integer, nullable=False)
    mes = database.Column(database.Integer, nullable=False)
    dia_inicio = database.Column(database.Integer, nullable=False)
    dia_fim = database.Column(database.Integer, nullable=False)
    motivo = database.Column(database.String(255), nullable=True)
    atualizado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    atualizado_em = database.Column(database.DateTime, nullable=True)


class FeriasJanelaHistorico(database.Model):
    """Quem mudou a janela de alteração de férias e quando (nada é apagado)."""
    __tablename__ = "sigdp_ferias_janela_historico"

    id = database.Column(database.Integer, primary_key=True)
    ano = database.Column(database.Integer, nullable=False)
    mes = database.Column(database.Integer, nullable=False)
    acao = database.Column(database.String(20), nullable=False)  # salvou / removeu
    dia_inicio = database.Column(database.Integer, nullable=False)
    dia_fim = database.Column(database.Integer, nullable=False)
    motivo = database.Column(database.String(255), nullable=True)
    user_id = database.Column(database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    em = database.Column(database.DateTime, nullable=False, default=now_manaus_naive)

    user = database.relationship('User', foreign_keys=[user_id])


class PafFeriasPlano(database.Model):
    __tablename__ = 'sigdp_paf_ferias_plano'

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=False)

    ano_referencia = database.Column(
        database.Integer, nullable=False)  # ex.: 2026
    direito_total_dias = database.Column(
        database.Integer, nullable=False)  # 30 ou 40

    # Período 1
    qtd_dias_p1 = database.Column(database.Integer, nullable=False)
    inicio_p1 = database.Column(database.Date, nullable=False)
    fim_p1 = database.Column(database.Date, nullable=False)
    mes_usufruto_p1 = database.Column(
        database.SmallInteger, nullable=False)  # 1..12

    # Período 2 (pode ser nulo p/ combos 30 dias que não usam)
    qtd_dias_p2 = database.Column(database.Integer, nullable=True)
    inicio_p2 = database.Column(database.Date, nullable=True)
    fim_p2 = database.Column(database.Date, nullable=True)
    mes_usufruto_p2 = database.Column(database.SmallInteger, nullable=True)

    # Período 3 (idem)
    qtd_dias_p3 = database.Column(database.Integer, nullable=True)
    inicio_p3 = database.Column(database.Date, nullable=True)
    fim_p3 = database.Column(database.Date, nullable=True)
    mes_usufruto_p3 = database.Column(database.SmallInteger, nullable=True)

    status = database.Column(database.String(
        30), default='pendente')  # pendente / aprovado_chefe / indeferido
    motivo_indeferimento = database.Column(database.Text, nullable=True)
    observacao_militar = database.Column(database.Text, nullable=True)
    avaliado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)
    avaliado_em = database.Column(database.DateTime, nullable=True)
    # Alteração feita pela chefia (necessidade do serviço da OBM)
    alterado_pela_chefia = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("0"))
    motivo_alteracao = database.Column(database.Text, nullable=True)
    periodos_originais = database.Column(database.Text, nullable=True)  # o que o militar pediu

    created_at = database.Column(
        database.DateTime, default=lambda: datetime.now(ZoneInfo("America/Manaus")))
    updated_at = database.Column(database.DateTime, default=lambda: datetime.now(
        ZoneInfo("America/Manaus")), onupdate=lambda: datetime.now(ZoneInfo("America/Manaus")))

    militar = database.relationship('Militar', foreign_keys=[militar_id])
    usuario = database.relationship('User', foreign_keys=[usuario_id])
    avaliado_por = database.relationship('User', foreign_keys=[avaliado_por_user_id])


def get_client_ip():
    # Se tiver proxy/reverse, o IP real pode vir no X-Forwarded-For
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr


class DepProcesso(database.Model):
    __tablename__ = "sigdp_dep_processo"

    id = database.Column(database.Integer, primary_key=True)
    protocolo = database.Column(database.String(
        40), unique=True, index=True, nullable=False)

    militar_id = database.Column(
        database.Integer, database.ForeignKey("servidor_publico.id"), nullable=False)
    ano = database.Column(database.Integer, nullable=False)

    # NOVO: metadata do dependente (1 processo = 1 dependente)
    dependente_nome = database.Column(database.String(200))
    grau_parentesco = database.Column(database.String(80))
    idade_dependente = database.Column(database.String(10))
    # NOVO: lista completa (processo pode ter vários dependentes)
    # lista [{nome,grau_parentesco,idade}, ...]
    dependentes_json = database.Column(JSONB)
    dependentes_qtd = database.Column(
        database.Integer, default=0, nullable=False)

    fim_imposto_renda = database.Column(
        database.Boolean, default=False, nullable=False)
    fim_cadastro_sistema = database.Column(
        database.Boolean, default=False, nullable=False)

    criado_em = database.Column(database.DateTime(
        timezone=True), nullable=False, server_default=func.now())

    status = database.Column(database.String(
        30), default="ENVIADO", nullable=False)
    enviado_em = database.Column(
        database.DateTime(timezone=True), nullable=False)
    enviado_ip = database.Column(database.String(45))

    conferido_em = database.Column(database.DateTime(timezone=True))
    conferido_ip = database.Column(database.String(45))
    conferido_por_id = database.Column(
        database.Integer, database.ForeignKey("sigdp_user.id"))

    indeferido_motivo = database.Column(database.Text)
    indeferido_em = database.Column(database.DateTime(timezone=True))
    indeferido_por_id = database.Column(
        database.Integer, database.ForeignKey("sigdp_user.id"))
    indeferido_ip = database.Column(database.String(45))

    militar = database.relationship("Militar")
    conferido_por = database.relationship(
        "User", foreign_keys=[conferido_por_id])
    arquivos = database.relationship(
        "DepArquivo", back_populates="processo", cascade="all, delete-orphan")
    acoes = database.relationship(
        "DepAcaoLog", back_populates="processo", cascade="all, delete-orphan")


class DepArquivo(database.Model):
    __tablename__ = "sigdp_dep_arquivo"

    id = database.Column(database.Integer, primary_key=True)
    processo_id = database.Column(
        database.Integer, database.ForeignKey("sigdp_dep_processo.id"), nullable=False)

    object_key = database.Column(database.Text, nullable=False)  # key no B2
    nome_original = database.Column(database.String(255))
    content_type = database.Column(database.String(120))

    criado_em = database.Column(database.DateTime(timezone=True), nullable=False,
                                server_default=func.now())

    processo = database.relationship("DepProcesso", back_populates="arquivos")


class DepAcaoLog(database.Model):
    __tablename__ = "sigdp_dep_acao_log"

    id = database.Column(database.Integer, primary_key=True)
    processo_id = database.Column(
        database.Integer, database.ForeignKey("sigdp_dep_processo.id"), nullable=False)

    acao = database.Column(database.String(50), nullable=False)
    # EX: "MILITAR_ENVIOU", "DRH_CONFERIU", "DRH_DEFERIU", "DRH_INDEFERIU"

    user_id = database.Column(database.Integer, database.ForeignKey(
        "sigdp_user.id"))  # pode ser null se quiser
    ip = database.Column(database.String(45))
    criado_em = database.Column(database.DateTime(timezone=True), nullable=False,
                                server_default=func.now(),)

    detalhes = database.Column(database.Text)

    processo = database.relationship("DepProcesso", back_populates="acoes")
    user = database.relationship("User")


class UserPermissao(database.Model):
    __tablename__ = "sigdp_user_permissao"
    id = database.Column(database.Integer, primary_key=True)
    user_id = database.Column(database.Integer, database.ForeignKey(
        "sigdp_user.id"), nullable=False, index=True)
    codigo = database.Column(database.String(50), nullable=False,
                             index=True)  # ex: "ANALISE_VINCULO"
    ativo = database.Column(database.Boolean, nullable=False, default=True)
    created_at = database.Column(database.DateTime, default=lambda: datetime.now(
        ZoneInfo("America/Manaus")), onupdate=lambda: datetime.now(ZoneInfo("America/Manaus")))

    __table_args__ = (
        database.UniqueConstraint(
            "user_id", "codigo", name="uq_user_perm_codigo"),
    )


class UserObmAcesso(database.Model):
    __tablename__ = "sigdp_user_obm_acesso"

    id = database.Column(database.Integer, primary_key=True)
    user_id = database.Column(database.Integer, database.ForeignKey(
        "sigdp_user.id"), nullable=False, index=True)
    obm_id = database.Column(database.Integer, database.ForeignKey(
        "obm.id"), nullable=False, index=True)

    # opcional: pra você distinguir “delegado” vs “supervisão” etc
    # DELEGADO | SUPERVISAO | TEMPORARIO...
    tipo = database.Column(database.String(30), default="DELEGADO")
    ativo = database.Column(database.Boolean, nullable=False, default=True)

    created_at = database.Column(
        database.DateTime,
        default=lambda: datetime.now(ZoneInfo("America/Manaus"))
    )

    user = database.relationship(
        "User", backref=database.backref("obms_delegadas", lazy="selectin"))
    obm = database.relationship("Obm")

    __table_args__ = (
        database.UniqueConstraint(
            "user_id", "obm_id", name="uq_user_obm_acesso"),
    )


class ObmGestao(database.Model):
    __tablename__ = "sigdp_obm_gestao"
    id = database.Column(database.Integer, primary_key=True)
    obm_gestora_id = database.Column(
        database.Integer, database.ForeignKey("obm.id"), nullable=False, index=True)
    obm_gerida_id = database.Column(
        database.Integer, database.ForeignKey("obm.id"), nullable=False, index=True)
    ativo = database.Column(database.Boolean, nullable=False, default=True)

    __table_args__ = (
        database.UniqueConstraint(
            "obm_gestora_id", "obm_gerida_id", name="uq_obm_gestao"),
    )


class TafAvaliacao(database.Model):
    __tablename__ = "sigdp_taf_avaliacao"

    id = database.Column(database.BigInteger, primary_key=True)

    militar_id = database.Column(database.BigInteger, database.ForeignKey(
        "servidor_publico.id"), nullable=False, index=True)
    avaliador_user_id = database.Column(database.BigInteger, database.ForeignKey(
        "sigdp_user.id"), nullable=False, index=True)

    sexo = database.Column(database.String(1), nullable=False,
                           index=True)            # 'M' / 'F'
    modalidade = database.Column(database.String(10), nullable=False,
                                 index=True)     # 'NORMAL' / 'ESPECIAL'
    atividade = database.Column(
        database.String(60), nullable=False, index=True)

    idade = database.Column(database.Integer, nullable=False)
    valor = database.Column(database.Numeric(10, 2), nullable=False)

    avaliador_label = database.Column(database.String(80))
    substituto_nome = database.Column(database.String(100))
    observacoes = database.Column(database.Text)

    resultado_ok = database.Column(
        database.Boolean, nullable=False, default=False)

    referencia = database.Column(database.String(50))
    score_linha = database.Column(database.String(50))

    criado_em = database.Column(database.DateTime, nullable=False,
                                default=now_manaus_naive, index=True)

    militar = database.relationship("Militar", backref="taf_avaliacoes")
    avaliador_user = database.relationship(
        "User", foreign_keys=[avaliador_user_id])

    __table_args__ = (
        Index("ix_taf_avaliacao_militar_data", "militar_id", "criado_em"),
        Index("ix_taf_avaliacao_atividade_data", "atividade", "criado_em"),
    )


class AuditoriaAtualizacaoCadastral(database.Model):
    __tablename__ = "sigdp_auditoria_atualizacao_cadastral"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey("servidor_publico.id"), nullable=False)
    user_id = database.Column(
        database.Integer, database.ForeignKey("sigdp_user.id"), nullable=False)
    acao = database.Column(database.String(50), nullable=False)
    ip_address = database.Column(database.String(45))
    user_agent = database.Column(database.String(255))
    criado_em = database.Column(
        database.DateTime, default=now_manaus_naive, onupdate=now_manaus_naive, nullable=False)
    observacao = database.Column(database.String(255))

    militar = database.relationship(
        "Militar", backref="auditorias_atualizacao")
    user = database.relationship("User", backref="auditorias_atualizacao")


class MilitarGraduacao(database.Model):
    __tablename__ = "sigdp_militar_graduacao"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        "servidor_publico.id"), nullable=False, index=True)
    curso = database.Column(database.String(255), nullable=False)
    instituicao = database.Column(database.String(255))
    ano_conclusao = database.Column(database.Integer)
    criado_em = database.Column(database.DateTime, default=now_manaus_naive)

    militar = database.relationship("Militar", backref="graduacoes_cadastrais")


class MilitarContatoEmergencia(database.Model):
    __tablename__ = "sigdp_militar_contato_emergencia"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        "servidor_publico.id"), nullable=False, index=True)
    nome = database.Column(database.String(120), nullable=False)
    parentesco = database.Column(database.String(80))
    telefone = database.Column(database.String(50), nullable=False)
    telefone_secundario = database.Column(database.String(50))
    observacao = database.Column(database.String(255))
    criado_em = database.Column(database.DateTime, default=now_manaus_naive)

    militar = database.relationship("Militar", backref="contatos_emergencia")


class MilitarConjuge(database.Model):
    __tablename__ = "sigdp_militar_conjuge"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        "servidor_publico.id"), nullable=False, unique=True, index=True)

    nome = database.Column(database.String(120), nullable=False)
    cpf = database.Column(database.String(20))
    telefone = database.Column(database.String(50))
    data_nascimento = database.Column(database.Date)
    endereco = database.Column(database.String(150))
    observacao = database.Column(database.String(255))
    criado_em = database.Column(database.DateTime, default=now_manaus_naive)
    atualizado_em = database.Column(
        database.DateTime, default=now_manaus_naive, onupdate=now_manaus_naive)

    militar = database.relationship(
        "Militar", backref=database.backref("conjuge_cadastral", uselist=False))


class MilitarConferenciaCadastral(database.Model):
    __tablename__ = "sigdp_militar_conferencia_cadastral"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer,
        database.ForeignKey("servidor_publico.id"),
        nullable=False,
        index=True
    )
    user_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id"),
        nullable=False,
        index=True
    )
    conferido_em = database.Column(
        database.DateTime,
        default=now_manaus_naive,
        nullable=False
    )
    observacao = database.Column(database.String(255))

    __table_args__ = (
        database.UniqueConstraint(
            "militar_id", "user_id",
            name="uq_militar_conferencia_cadastral_militar_user"
        ),
    )

    militar = database.relationship(
        "Militar",
        backref=database.backref(
            "conferencias_cadastrais",
            lazy=True,
            cascade="all, delete-orphan"
        )
    )
    user = database.relationship(
        "User",
        backref=database.backref("conferencias_cadastrais_user", lazy=True)
    )


class ImportacaoMilitarHistorico(database.Model):
    __tablename__ = "sigdp_importacao_militar_historico"

    id = database.Column(database.Integer, primary_key=True)
    usuario_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )
    nome_arquivo = database.Column(database.String(255), nullable=False)
    # complementar / sobrescrever
    modo = database.Column(database.String(30), nullable=False)
    total_linhas = database.Column(database.Integer, nullable=False, default=0)
    inseridos = database.Column(database.Integer, nullable=False, default=0)
    atualizados = database.Column(database.Integer, nullable=False, default=0)
    ignorados = database.Column(database.Integer, nullable=False, default=0)
    obm_id = database.Column(
        database.Integer,
        database.ForeignKey("obm.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    campos_json = database.Column(database.Text, nullable=True)
    relatorio_json = database.Column(database.Text, nullable=True)
    criado_em = database.Column(
        database.DateTime, nullable=False, default=datetime.utcnow)

    usuario = database.relationship(
        "User", backref="historico_importacoes_militar")
    obm = database.relationship("Obm")


class LogExportacaoExcel(database.Model):
    __tablename__ = "sigdp_log_exportacao_excel"

    id = database.Column(database.Integer, primary_key=True)
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    # Para saber de qual tela o cara baixou
    nome_relatorio = database.Column(database.String(150))
    data_download = database.Column(
        database.DateTime, default=now_manaus_naive)
    ip_address = database.Column(database.String(45))
    colunas_selecionadas = database.Column(database.Text)
    filtros_aplicados = database.Column(database.Text)

    # Se quiser acessar os dados do usuário a partir do log depois:
    usuario = database.relationship('User', backref='logs_exportacao')


class LogAcesso(database.Model):
    __tablename__ = "sigdp_log_acesso"

    id = database.Column(database.Integer, primary_key=True)
    # Deixamos nullable=True porque na tela de login o cara ainda não tem ID
    usuario_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=True)

    rota_acessada = database.Column(database.String(255))
    # Ex: GET (abriu a tela), POST (enviou formulário)
    metodo = database.Column(database.String(10))
    ip_address = database.Column(database.String(45))
    # Pega o navegador/celular do cara
    user_agent = database.Column(database.String(255))
    # Guardado como UTC naive; a tela de auditoria converte para Manaus.
    data_acesso = database.Column(database.DateTime, default=datetime.utcnow)

    # Relacionamento para buscar o nome do cara depois
    usuario = database.relationship('User', backref='logs_de_rota')


class JuntaFechamentoBg(database.Model):
    __tablename__ = "sigdp_junta_fechamento_bg"

    id = database.Column(database.Integer, primary_key=True)
    data_referencia = database.Column(
        database.Date, nullable=False, index=True)
    nota_bg = database.Column(database.String(80), nullable=False, index=True)
    sessao = database.Column(database.String(30), nullable=False)
    observacao = database.Column(database.Text, nullable=True)
    arquivo_docx = database.Column(database.String(255), nullable=True)

    usuario_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id"),
        nullable=False,
        index=True
    )

    finalizado_em = database.Column(
        database.DateTime, default=now_manaus_naive, nullable=False)
    created_at = database.Column(
        database.DateTime, default=now_manaus_naive, nullable=False)

    # ---- Errata ----
    # Uma errata não fecha lançamentos pendentes: ela corrige uma nota já
    # publicada. `fechamento_original_id` aponta pra nota sendo corrigida;
    # `numero_bg_publicacao`/`data_bg_publicacao` guardam o Boletim Geral
    # ONDE ela saiu de fato (nem sempre é o mesmo dia/número da nota da Junta).
    eh_errata = database.Column(
        database.Boolean, nullable=False, default=False)
    fechamento_original_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_junta_fechamento_bg.id"),
        nullable=True,
        index=True
    )
    numero_bg_publicacao = database.Column(database.String(80), nullable=True)
    data_bg_publicacao = database.Column(database.Date, nullable=True)
    onde_se_le = database.Column(database.Text, nullable=True)
    leia_se = database.Column(database.Text, nullable=True)

    usuario = database.relationship("User", backref="fechamentos_bg_junta")
    licencas = database.relationship(
        "Licencas", back_populates="fechamento_bg")
    fechamento_original = database.relationship(
        "JuntaFechamentoBg", remote_side=[id], backref="erratas")


class Licencas(database.Model):
    __tablename__ = "sigdp_licencas"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(
        database.Integer,
        database.ForeignKey("servidor_publico.id"),
        nullable=False,
        index=True
    )

    tipo_licenca = database.Column(
        database.String(20), nullable=False, index=True)

    recebimento_bg = database.Column(database.String(50), nullable=True)
    fechamento_bg_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_junta_fechamento_bg.id"),
        nullable=True,
        index=True
    )

    qtd_dias = database.Column(database.Integer, nullable=False)
    data_inicio = database.Column(database.Date, nullable=False, index=True)
    data_fim = database.Column(database.Date, nullable=False, index=True)
    status = database.Column(database.String(40), nullable=False, index=True)
    sessao = database.Column(database.String(30), nullable=False)

    # Data em que a Junta se reuniu. É a primeira coisa que o operador preenche
    # na tela — nullable só por causa dos registros antigos, que foram gravados
    # antes do campo existir.
    data_sessao = database.Column(database.Date, nullable=True, index=True)

    numero_bg_curso = database.Column(database.String(80), nullable=True)
    data_extenso_curso = database.Column(database.String(120), nullable=True)

    # Inspeção para fins de curso: `curso_id` quando o curso veio do catálogo
    # (tabela `curso`) e `curso_nome` sempre preenchido — inclusive quando o
    # operador digitou um curso novo em "Outros". Guardar o nome de propósito:
    # a nota do BG precisa do texto exato daquele dia, mesmo que o catálogo
    # mude depois.
    curso_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_curso.id"),
        nullable=True,
        index=True
    )
    curso_nome = database.Column(database.String(150), nullable=True)

    # Resultado livre de "outros" (ex.: CURSO_OUTRO) — o texto que o operador
    # digitou quando nenhum resultado padrão da lista serve.
    resultado_detalhe = database.Column(database.String(160), nullable=True)

    # AO (Exame de Controle de Atestado de Origem) e ISO (Parecer Técnico de
    # Inquérito Sanitário de Origem): referência da portaria (texto livre,
    # digitado à mão — ainda não existe uma base de BGs pra puxar sozinho) e
    # a data em que ela foi publicada, que sai por extenso na nota do BG.
    portaria = database.Column(database.String(255), nullable=True)
    data_publicacao = database.Column(database.Date, nullable=True)

    # Só ISO usa: data do acidente que originou o inquérito — entra no texto
    # do parecer quando o resultado é sobre relação de causa e efeito com um
    # acidente específico.
    data_acidente = database.Column(database.Date, nullable=True)

    # Reavaliação ao término da LTS: se marcado, o militar precisa voltar à
    # Junta quando o prazo acabar (vira AGUARDANDO_INSPECAO). Se desmarcado,
    # ele já é considerado apto automaticamente no término — e a nota do BG
    # que fechar aquele dia (ou um dia depois) deve trazê-lo como apto.
    # Default True preserva o comportamento conservador de sempre reavaliar.
    reavaliar_ao_termino = database.Column(
        database.Boolean, nullable=False, default=True)

    # Inspeção on-line ou presencial — não entra na nota de BG, é só pra
    # estatística de quantas inspeções a Junta fez remotamente.
    online = database.Column(database.Boolean, nullable=False, default=False)

    observacao = database.Column(database.Text, nullable=True)

    created_at = database.Column(
        database.DateTime, default=now_manaus_naive, nullable=False
    )

    usuario_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id"),
        nullable=False,
        index=True
    )

    militar = database.relationship("Militar", backref="licencas")
    usuario = database.relationship("User", backref="licencas_junta")
    fechamento_bg = database.relationship(
        "JuntaFechamentoBg", back_populates="licencas")
    curso = database.relationship("Curso")

    restricoes = database.relationship(
        "LicencaRestricao",
        back_populates="licenca",
        cascade="all, delete-orphan",
        lazy="selectin"
    )


class JuntaRestricaoTipo(database.Model):
    """
    Catálogo dos tipos de restrição que a Junta marca num parecer de
    "APTO COM RESTRIÇÕES/RECOMENDAÇÕES". Vira a lista de checkboxes da tela.
    Quando o operador digita uma restrição nova em "Outros", ela entra aqui e
    já aparece marcável no próximo lançamento.
    """
    __tablename__ = "sigdp_junta_restricao_tipo"

    id = database.Column(database.Integer, primary_key=True)
    nome = database.Column(database.String(160), nullable=False, unique=True)
    ativo = database.Column(database.Boolean, nullable=False, default=True)
    ordem = database.Column(database.Integer, nullable=False, default=100)

    created_at = database.Column(
        database.DateTime, default=now_manaus_naive, nullable=False)

    lancamentos = database.relationship(
        "LicencaRestricao", back_populates="tipo", lazy="selectin")

    def __repr__(self):
        return f"<JuntaRestricaoTipo {self.nome}>"


class LicencaRestricao(database.Model):
    """
    Liga um lançamento da Junta às restrições marcadas nele. É N:N de propósito:
    o mesmo militar pode receber várias restrições no mesmo parecer, e ganhar
    outras em pareceres seguintes.
    """
    __tablename__ = "sigdp_licenca_restricao"

    id = database.Column(database.Integer, primary_key=True)

    licenca_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_licencas.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    restricao_tipo_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_junta_restricao_tipo.id"),
        nullable=False,
        index=True
    )

    # Detalhe livre daquela restrição específica (ex.: "por 60 dias").
    detalhe = database.Column(database.String(255), nullable=True)

    created_at = database.Column(
        database.DateTime, default=now_manaus_naive, nullable=False)

    licenca = database.relationship("Licencas", back_populates="restricoes")
    tipo = database.relationship(
        "JuntaRestricaoTipo", back_populates="lancamentos")

    __table_args__ = (
        database.UniqueConstraint(
            "licenca_id", "restricao_tipo_id", name="uq_licenca_restricao"),
    )


class ConferenciaPagadoria(database.Model):
    __tablename__ = "sigdp_conferencia_pagadoria"

    id = database.Column(database.Integer, primary_key=True)

    militar_id = database.Column(
        database.Integer,
        database.ForeignKey("servidor_publico.id"),
        nullable=False,
        unique=True,
        index=True
    )

    conferido = database.Column(
        database.Boolean, nullable=False, default=False)

    conferido_por_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id"),
        nullable=True,
        index=True
    )

    conferido_em = database.Column(
        database.DateTime,
        nullable=True
    )

    observacao = database.Column(database.String(255))

    criado_em = database.Column(
        database.DateTime,
        default=now_manaus_naive,
        nullable=False
    )

    atualizado_em = database.Column(
        database.DateTime,
        default=now_manaus_naive,
        onupdate=now_manaus_naive,
        nullable=False
    )

    militar = database.relationship(
        "Militar",
        backref=database.backref("conferencia_pagadoria", uselist=False)
    )

    conferido_por = database.relationship(
        "User",
        foreign_keys=[conferido_por_id]
    )


class Curso(database.Model):
    __tablename__ = "sigdp_curso"

    id = database.Column(database.Integer, primary_key=True)
    # Ex: Mergulho, Incêndio Florestal
    nome = database.Column(database.String(100), unique=True, nullable=False)
    descricao = database.Column(database.String(255))

    criado_em = database.Column(database.DateTime, default=now_manaus_naive)

    # Relacionamento com a tabela associativa
    militares = database.relationship(
        "MilitarCurso",
        back_populates="curso",
        cascade="all, delete-orphan",
        lazy="selectin"
    )


class MilitarCurso(database.Model):
    __tablename__ = "sigdp_militar_curso"

    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(database.Integer, database.ForeignKey(
        'servidor_publico.id', ondelete="CASCADE"), nullable=False, index=True)
    curso_id = database.Column(database.Integer, database.ForeignKey(
        'sigdp_curso.id', ondelete="CASCADE"), nullable=False, index=True)

    # Opcional: posso guardar quando ele se formou e quem registrou
    data_conclusao = database.Column(database.Date)
    criado_em = database.Column(database.DateTime, default=now_manaus_naive)

    comprovante_url = database.Column(database.String(500), nullable=True)

    # Relacionamentos
    militar = database.relationship(
        "Militar", back_populates="cursos_especializacao")
    curso = database.relationship("Curso", back_populates="militares")

    # Garante que o mesmo militar não seja cadastrado duas vezes no mesmo curso acidentalmente
    __table_args__ = (
        database.UniqueConstraint(
            'militar_id', 'curso_id', name='uq_militar_curso'),
    )


# ---------------------------------------------------------------------------
# CURSOS CBMAM — plataforma de inscrição
#
# `Curso` (acima) já guarda o catálogo (nome/descrição) de cursos que um
# militar pode ter concluído. `CursoAndamento` é uma "edição aberta" desse
# curso — quando a BM-3 abre inscrições, com data de início/fim do curso em
# si e prazo de inscrição, pra quem é destinado (combatente/saúde) e quais
# postos/graduações podem se inscrever. `SolicitacaoInscricaoCurso` é o
# pedido de inscrição de um militar, com o PDF anexado e o parecer da BM-3.
# ---------------------------------------------------------------------------

class CursoAndamento(database.Model):
    __tablename__ = "sigdp_curso_andamento"

    id = database.Column(database.Integer, primary_key=True)
    curso_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso.id'), nullable=False, index=True)

    data_inicio = database.Column(database.Date, nullable=False)
    data_fim = database.Column(database.Date, nullable=False)
    data_limite_inscricao = database.Column(database.Date, nullable=False)

    # 'COMBATENTE' | 'SAUDE' | 'AMBOS' — mesmo critério já usado na home
    # (Militar.especialidade_id == 16 é combatente, o resto é saúde).
    destinado_a = database.Column(database.String(20), nullable=False)

    criado_em = database.Column(
        database.DateTime(timezone=True), server_default=func.now(), nullable=False)
    criado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    # Cancelamento: a edição continua no banco (histórico, solicitações já
    # recebidas) — só para de aceitar inscrição nova. O mesmo curso do
    # catálogo pode ganhar uma edição nova depois, normalmente.
    cancelado = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))
    cancelado_em = database.Column(database.DateTime(timezone=True))
    cancelado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    # A BM-3 decide, por edição, se além dos militares do CBMAM ela também
    # aceita inscrição de público externo (civil ou militar de outra força —
    # ver PessoaExterna). Sem isso marcado, a edição continua só interna.
    aberto_publico_externo = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))

    curso = database.relationship('Curso')
    criado_por = database.relationship('User', foreign_keys=[criado_por_user_id])
    cancelado_por = database.relationship('User', foreign_keys=[cancelado_por_user_id])
    postos_grad = database.relationship(
        'CursoAndamentoPostoGrad', cascade='all, delete-orphan', backref='curso_andamento')
    solicitacoes = database.relationship(
        'SolicitacaoInscricaoCurso', cascade='all, delete-orphan', backref='curso_andamento')
    solicitacoes_externo = database.relationship(
        'SolicitacaoInscricaoCursoExterno', cascade='all, delete-orphan', backref='curso_andamento')
    disciplinas = database.relationship(
        'CursoAndamentoDisciplina', cascade='all, delete-orphan', backref='curso_andamento',
        order_by='CursoAndamentoDisciplina.id')

    @property
    def inscricoes_abertas(self):
        return not self.cancelado and date.today() <= self.data_limite_inscricao


class CursoAndamentoPostoGrad(database.Model):
    __tablename__ = "sigdp_curso_andamento_posto_grad"

    id = database.Column(database.Integer, primary_key=True)
    curso_andamento_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso_andamento.id', ondelete='CASCADE'),
        nullable=False, index=True)
    posto_grad_id = database.Column(
        database.Integer, database.ForeignKey('posto_graduacao.id'), nullable=False)

    posto_grad = database.relationship('PostoGrad')

    __table_args__ = (
        database.UniqueConstraint(
            'curso_andamento_id', 'posto_grad_id', name='uq_curso_andamento_posto_grad'),
    )


class CursoAndamentoDisciplina(database.Model):
    """Disciplina de uma edição específica do curso (não do catálogo) —
    a mesma edição do próximo ano pode ter uma grade totalmente diferente.
    Vira a "ementa do curso" exibida pro militar e pro público externo."""
    __tablename__ = "sigdp_curso_andamento_disciplina"

    id = database.Column(database.Integer, primary_key=True)
    curso_andamento_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso_andamento.id', ondelete='CASCADE'),
        nullable=False, index=True)

    nome = database.Column(database.String(150), nullable=False)
    carga_horaria = database.Column(database.Integer, nullable=False)  # em horas
    descricao = database.Column(database.Text)

    criado_em = database.Column(
        database.DateTime(timezone=True), server_default=func.now(), nullable=False)


class SolicitacaoInscricaoCurso(database.Model):
    __tablename__ = "sigdp_solicitacao_inscricao"

    id = database.Column(database.Integer, primary_key=True)
    curso_andamento_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso_andamento.id'), nullable=False, index=True)
    militar_id = database.Column(
        database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False, index=True)

    nome_original = database.Column(database.String(255), nullable=False)
    content_type = database.Column(database.String(100), nullable=False)
    tamanho_bytes = database.Column(database.Integer)
    # URL pública do PDF no servidor próprio do CBMAM (ver
    # src.decorators.utils_pdf_bucket.upload_pdf_para_servidor) — mesma API
    # já usada por Gestão de Chefia pra comprovantes.
    url_arquivo = database.Column(database.String(500), nullable=False)

    criado_em = database.Column(
        database.DateTime(timezone=True), server_default=func.now(), nullable=False)

    # None = aguardando análise da BM-3; True = deferido; False = indeferido
    deferido = database.Column(database.Boolean)
    analisado_em = database.Column(database.DateTime(timezone=True))
    analisado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    observacao_analise = database.Column(database.Text)

    # Só faz sentido depois de deferido — a BM-3 confirma que o aluno de
    # fato concluiu esta edição do curso (frequência/prova/o que for).
    concluido = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))
    concluido_em = database.Column(database.DateTime(timezone=True))
    concluido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    militar = database.relationship('Militar')
    analisado_por = database.relationship('User', foreign_keys=[analisado_por_user_id])
    concluido_por = database.relationship('User', foreign_keys=[concluido_por_user_id])

    __table_args__ = (
        database.UniqueConstraint(
            'curso_andamento_id', 'militar_id', name='uq_solicitacao_curso_militar'),
    )


# ---------------------------------------------------------------------------
# CURSOS CBMAM — auditoria
#
# `SolicitacaoInscricaoCurso.deferido/analisado_em/analisado_por/observacao`
# guardam só a decisão ATUAL — quando a BM-3 corrige uma análise (deferiu
# errado, corrige pra indeferido), esses campos são sobrescritos e a decisão
# antiga se perde. Pra fins de auditoria isso não pode acontecer: cada
# análise (a primeira e qualquer correção) vira uma linha aqui, sem apagar
# nada. O mesmo vale pra CursoAndamento — o mesmo curso do catálogo pode
# abrir edição em anos diferentes (todas ficam guardadas, nunca apagadas),
# e cada cancelamento/reativação/edição de uma edição também fica registrado.
# ---------------------------------------------------------------------------

class AuditoriaSolicitacaoCurso(database.Model):
    __tablename__ = "sigdp_auditoria_solicitacao_curso"

    id = database.Column(database.Integer, primary_key=True)
    solicitacao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_solicitacao_inscricao.id'), nullable=False, index=True)

    de_status = database.Column(database.String(30))
    para_status = database.Column(database.String(30), nullable=False)
    observacao = database.Column(database.Text)

    alterado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_alteracao = database.Column(
        database.DateTime(timezone=True), nullable=False, server_default=func.now())

    solicitacao = database.relationship(
        'SolicitacaoInscricaoCurso',
        backref=database.backref('auditorias', cascade='all, delete-orphan'))
    alterado_por = database.relationship('User')


class AuditoriaCursoAndamento(database.Model):
    __tablename__ = "sigdp_auditoria_curso_andamento"

    id = database.Column(database.Integer, primary_key=True)
    curso_andamento_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso_andamento.id'), nullable=False, index=True)

    # 'CRIADO' | 'EDITADO' | 'CANCELADO' | 'REATIVADO'
    evento = database.Column(database.String(30), nullable=False)
    detalhes = database.Column(database.Text)

    realizado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    realizado_em = database.Column(
        database.DateTime(timezone=True), nullable=False, server_default=func.now())

    curso_andamento = database.relationship(
        'CursoAndamento',
        backref=database.backref('auditorias', cascade='all, delete-orphan'))
    realizado_por = database.relationship('User')


# ---------------------------------------------------------------------------
# CURSOS CBMAM — público externo (civil ou militar de outra força)
#
# Caminho paralelo ao de cima, propositalmente sem misturar com Militar: uma
# pessoa de fora não tem matrícula, posto_grad_id nem especialidade_id do
# CBMAM, então a elegibilidade dela pra uma edição não pode ser decidida do
# mesmo jeito (CursoAndamentoPostoGrad) — é só "a edição está marcada como
# CursoAndamento.aberto_publico_externo e ainda está com inscrição aberta".
# ---------------------------------------------------------------------------

class Forca(database.Model):
    __tablename__ = "sigdp_forca"

    id = database.Column(database.Integer, primary_key=True)
    sigla = database.Column(database.String(20), nullable=False)
    nome = database.Column(database.String(60), nullable=False)


class PessoaExterna(database.Model):
    __tablename__ = "sigdp_pessoa_externa"

    id = database.Column(database.Integer, primary_key=True)
    user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'), nullable=False, unique=True, index=True)

    nome_completo = database.Column(database.String(150), nullable=False)
    cpf = database.Column(database.String(50), nullable=False)
    # Só dígitos, únicos — mesmo padrão de User.cpf_norm. `cpf` guarda a
    # versão com máscara pra exibição; `cpf_norm` é o que garante unicidade
    # e o que se usa pra comparar (a máscara pode variar, os dígitos não).
    cpf_norm = database.Column(database.String(11), nullable=False, unique=True)
    telefone = database.Column(database.String(20))
    telefone_norm = database.Column(database.String(11), unique=True)
    email = database.Column(database.String(100))
    instituicao_origem = database.Column(database.String(150))

    # 'MILITAR' | 'CIVIL'
    tipo_pessoa = database.Column(database.String(10), nullable=False)

    # Só preenchido quando tipo_pessoa='MILITAR' — as 4 forças (Exército,
    # Marinha, Aeronáutica, Polícia Militar). Posto/graduação e quadro são
    # texto livre porque cada força tem nomenclatura própria de patente.
    forca_id = database.Column(database.Integer, database.ForeignKey('sigdp_forca.id'))
    posto_graduacao = database.Column(database.String(80))
    quadro = database.Column(database.String(80))

    criado_em = database.Column(
        database.DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = database.relationship('User')
    forca = database.relationship('Forca')


class SolicitacaoInscricaoCursoExterno(database.Model):
    __tablename__ = "sigdp_solicitacao_inscricao_externo"

    id = database.Column(database.Integer, primary_key=True)
    curso_andamento_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_curso_andamento.id'), nullable=False, index=True)
    pessoa_externa_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_pessoa_externa.id'), nullable=False, index=True)

    nome_original = database.Column(database.String(255), nullable=False)
    content_type = database.Column(database.String(100), nullable=False)
    tamanho_bytes = database.Column(database.Integer)
    url_arquivo = database.Column(database.String(500), nullable=False)

    criado_em = database.Column(
        database.DateTime(timezone=True), server_default=func.now(), nullable=False)

    # None = aguardando análise da BM-3; True = deferido; False = indeferido
    deferido = database.Column(database.Boolean)
    analisado_em = database.Column(database.DateTime(timezone=True))
    analisado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    observacao_analise = database.Column(database.Text)

    # Só faz sentido depois de deferido — a BM-3 confirma que o aluno de
    # fato concluiu esta edição do curso.
    concluido = database.Column(
        database.Boolean, nullable=False, default=False, server_default=text("false"))
    concluido_em = database.Column(database.DateTime(timezone=True))
    concluido_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))

    pessoa_externa = database.relationship('PessoaExterna')
    analisado_por = database.relationship('User', foreign_keys=[analisado_por_user_id])
    concluido_por = database.relationship('User', foreign_keys=[concluido_por_user_id])

    __table_args__ = (
        database.UniqueConstraint(
            'curso_andamento_id', 'pessoa_externa_id', name='uq_solicitacao_curso_externo'),
    )


class AuditoriaSolicitacaoCursoExterno(database.Model):
    __tablename__ = "sigdp_auditoria_solicitacao_curso_externo"

    id = database.Column(database.Integer, primary_key=True)
    solicitacao_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_solicitacao_inscricao_externo.id'), nullable=False, index=True)

    de_status = database.Column(database.String(30))
    para_status = database.Column(database.String(30), nullable=False)
    observacao = database.Column(database.Text)

    alterado_por_user_id = database.Column(
        database.Integer, database.ForeignKey('sigdp_user.id'))
    data_alteracao = database.Column(
        database.DateTime(timezone=True), nullable=False, server_default=func.now())

    solicitacao = database.relationship(
        'SolicitacaoInscricaoCursoExterno',
        backref=database.backref('auditorias', cascade='all, delete-orphan'))
    alterado_por = database.relationship('User')


class EfetivoDiarioOBM(database.Model):
    __tablename__ = 'sigdp_efetivo_diario_obm'
    
    id = database.Column(database.Integer, primary_key=True)
    militar_id = database.Column(database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    obm_id = database.Column(database.Integer, database.ForeignKey('obm.id'), nullable=False)
    
    # Situação Gerencial (LTS, Férias, etc - Exclusivo da OBM)
    modalidade_id = database.Column(database.Integer, database.ForeignKey('modalidade.id'), nullable=True)
    inicio_periodo = database.Column(database.Date, nullable=True)
    fim_periodo = database.Column(database.Date, nullable=True)
    
    comprovante_modalidade_url = database.Column(database.String(500), nullable=True)

    # Controle de Presença / Lotação / Empréstimo
    presente_na_obm = database.Column(database.Boolean, default=True) # True = Presente, False = Fora
    local_disposicao = database.Column(database.String(255), nullable=True) # Ex: "Curso no RJ", "Cedeu para OBM X"
    
    # NOVO: Viatura Diária (Não altera o registro oficial da DP)
    viatura_diaria_id = database.Column(database.Integer, database.ForeignKey('sigdp_viaturas.id'), nullable=True)

    # Auditoria interna
    atualizado_em = database.Column(database.DateTime, default=now_manaus_naive)
    atualizado_por = database.Column(database.Integer, database.ForeignKey('sigdp_user.id'))

    # Relacionamentos
    militar = database.relationship('Militar', backref='situacao_diaria')
    modalidade = database.relationship('Modalidade')
    viatura_diaria = database.relationship('Viaturas')


class HistoricoEfetivoDiario(database.Model):
    __tablename__ = 'sigdp_historico_efetivo_diario'
    
    # ID único do registro histórico
    id = database.Column(database.Integer, primary_key=True)
    
    # Dados de quem e onde
    militar_id = database.Column(database.Integer, database.ForeignKey('servidor_publico.id'), nullable=False)
    obm_id = database.Column(database.Integer, database.ForeignKey('obm.id'), nullable=False)
    
    comprovante_modalidade_url = database.Column(database.String(500), nullable=True)

    # A cópia exata da situação no momento em que o chefe salvou
    modalidade_id = database.Column(database.Integer, database.ForeignKey('modalidade.id'), nullable=True)
    inicio_periodo = database.Column(database.Date, nullable=True)
    fim_periodo = database.Column(database.Date, nullable=True)
    presente_na_obm = database.Column(database.Boolean, nullable=False)
    local_disposicao = database.Column(database.String(255), nullable=True)
    viatura_diaria_id = database.Column(database.Integer, database.ForeignKey('sigdp_viaturas.id'), nullable=True)

    # Carimbo de Tempo e Autoria (Essencial para relatórios de "quantas vezes")
    data_registro = database.Column(database.DateTime, default=now_manaus_naive, nullable=False)
    registrado_por = database.Column(database.Integer, database.ForeignKey('sigdp_user.id'), nullable=False)

    # Relacionamentos (Opcional, mas ajuda nas queries futuras)
    militar = database.relationship('Militar')
    obm = database.relationship('Obm')
    modalidade = database.relationship('Modalidade')
    viatura_diaria = database.relationship('Viaturas')
    usuario = database.relationship('User')


# ==========================================================================
# MOVIMENTAÇÃO DE OBM -> CONTAS DE USUÁRIO DO MILITAR
#
# Quando o vínculo de OBM do militar (MilitarObmFuncao, tipo 1 = OBM 1,
# tipo 2 = OBM 2) muda, o obm_id_1/obm_id_2 das contas dele (ADMIN e
# MILITAR) acompanha. Vale pra qualquer caminho que movimente o militar
# (cadastro/edição, importação de planilha, cadete...), porque roda no
# commit da sessão, não numa rota específica.
#
# Só mexe no slot que de fato mudou nesta transação: se o militar foi
# movimentado só na OBM 1, o obm_id_2 da conta fica como está (chefe com
# segunda OBM atribuída manualmente não perde o acesso por tabela).
# Se o vínculo do slot foi encerrado sem um novo, o slot fica vazio.
# ==========================================================================

from sqlalchemy import event as _sa_event, inspect as _sa_inspect, or_ as _sa_or
from sqlalchemy.orm import Session as _SaSession

_SYNC_OBM_PENDENTE = "_sync_obm_usuario_pendente"
_CAMPOS_MOF_MOVIMENTACAO = ("obm_id", "obm", "data_fim", "tipo", "militar_id", "militar")


def _slots_alterados_mof(registro, novo=False, removido=False):
    """Slots (1/2) afetados por um MilitarObmFuncao novo, alterado ou removido."""
    if novo or removido:
        return {registro.tipo}

    estado = _sa_inspect(registro)
    mudou = any(estado.attrs[c].history.has_changes() for c in _CAMPOS_MOF_MOVIMENTACAO)
    if not mudou:
        return set()
    slots = {registro.tipo}
    slots.update(estado.attrs.tipo.history.deleted or ())  # trocou de tipo
    return slots


@_sa_event.listens_for(_SaSession, "before_flush")
def _sync_obm_coletar(session, flush_context, instances):
    pendentes = None
    grupos = ((session.new, True, False), (session.dirty, False, False), (session.deleted, False, True))
    for objetos, novo, removido in grupos:
        for obj in objetos:
            if not isinstance(obj, MilitarObmFuncao):
                continue
            slots = _slots_alterados_mof(obj, novo=novo, removido=removido) & {1, 2}
            if slots:
                if pendentes is None:
                    pendentes = session.info.setdefault(_SYNC_OBM_PENDENTE, [])
                pendentes.append((obj, slots))


def _contas_do_militar(session, militar):
    filtros = [User.militar_id == militar.id]
    if getattr(militar, "usuario_id", None):
        filtros.append(User.id == militar.usuario_id)
    cpf = re.sub(r"\D", "", militar.cpf or "")
    if len(cpf) == 11:
        filtros.append(User.cpf_norm == cpf)
    return (
        session.query(User)
        .filter(_sa_or(*filtros))
        .filter(_sa_or(User.tipo_perfil.is_(None), User.tipo_perfil != PERFIL_EXTERNO))
        .all()
    )


def _aplicar_obm_nas_contas(session, militar_id, slots):
    militar = session.get(Militar, militar_id)
    if not militar:
        return

    obm_vigente = {}
    for tipo in slots:
        registro = (
            session.query(MilitarObmFuncao.obm_id)
            .filter(
                MilitarObmFuncao.militar_id == militar_id,
                MilitarObmFuncao.tipo == tipo,
                MilitarObmFuncao.data_fim.is_(None),
            )
            .order_by(MilitarObmFuncao.id.desc())
            .first()
        )
        obm_vigente[tipo] = registro.obm_id if registro else None

    # O SIGDP (/militares) é a fonte da OBM por enquanto: a OBM 1 trocada
    # aqui vira também a lotação da ficha no SIGA (servidor_publico.obm_id).
    if obm_vigente.get(1) and militar.obm_lotacao_id != obm_vigente[1]:
        militar.obm_lotacao_id = obm_vigente[1]

    for conta in _contas_do_militar(session, militar):
        if 1 in obm_vigente and conta.obm_id_1 != obm_vigente[1]:
            conta.obm_id_1 = obm_vigente[1]
        if 2 in obm_vigente and conta.obm_id_2 != obm_vigente[2]:
            conta.obm_id_2 = obm_vigente[2]


@_sa_event.listens_for(_SaSession, "before_commit")
def _sync_obm_aplicar(session):
    tem_mof_sujo = any(
        isinstance(obj, MilitarObmFuncao)
        for obj in (*session.new, *session.dirty, *session.deleted)
    )
    if not tem_mof_sujo and not session.info.get(_SYNC_OBM_PENDENTE):
        return

    # Garante que mudanças ainda não enviadas passem pelo before_flush
    # (e que as consultas abaixo enxerguem o estado final).
    session.flush()

    pendentes = session.info.pop(_SYNC_OBM_PENDENTE, [])
    por_militar = {}
    for registro, slots in pendentes:
        militar_id = registro.militar_id
        if militar_id:
            por_militar.setdefault(militar_id, set()).update(slots)

    with session.no_autoflush:
        for militar_id, slots in por_militar.items():
            _aplicar_obm_nas_contas(session, militar_id, slots)
    # As contas alteradas aqui são gravadas pelo próprio commit em seguida.


@_sa_event.listens_for(_SaSession, "after_rollback")
@_sa_event.listens_for(_SaSession, "after_soft_rollback")
def _sync_obm_descartar(session, *args):
    session.info.pop(_SYNC_OBM_PENDENTE, None)


# =========================================================
# PESQUISA INSTITUCIONAL — LNTD / ESASP (Trilhas e Cursos)
# =========================================================

class PesquisaInstitucionalCurso(database.Model):
    __tablename__ = "sigdp_pesquisa_institucional_curso"

    id = database.Column(database.Integer, primary_key=True, autoincrement=True)
    secao_codigo = database.Column(database.String(10), nullable=False, index=True)
    secao_titulo = database.Column(database.String(180), nullable=False)
    ordem_secao = database.Column(database.Integer, nullable=False, default=1)
    nome = database.Column(database.String(255), nullable=False)
    ordem_curso = database.Column(database.Integer, nullable=False, default=1)
    ativo = database.Column(database.Boolean, nullable=False, default=True)


class PesquisaInstitucionalResposta(database.Model):
    __tablename__ = "sigdp_pesquisa_institucional_resposta"

    id = database.Column(database.Integer, primary_key=True, autoincrement=True)
    ano_referencia = database.Column(database.Integer, nullable=False, default=2026, index=True)
    militar_id = database.Column(
        database.Integer,
        database.ForeignKey("servidor_publico.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sugestao_cursos_nao_listados = database.Column(database.Text, nullable=True)
    ip_address = database.Column(database.String(64), nullable=True)
    criado_em = database.Column(
        database.DateTime,
        nullable=False,
        default=now_manaus_naive,
    )
    atualizado_em = database.Column(
        database.DateTime,
        nullable=False,
        default=now_manaus_naive,
        onupdate=now_manaus_naive,
    )

    militar = database.relationship("Militar", foreign_keys=[militar_id])
    user = database.relationship("User", foreign_keys=[user_id])
    avaliacoes = database.relationship(
        "PesquisaInstitucionalAvaliacao",
        back_populates="resposta",
        cascade="all, delete-orphan",
    )


class PesquisaInstitucionalAvaliacao(database.Model):
    __tablename__ = "sigdp_pesquisa_institucional_avaliacao"
    __table_args__ = (
        database.UniqueConstraint(
            "resposta_id", "curso_id", name="uq_pesq_inst_resp_curso"
        ),
    )

    id = database.Column(database.Integer, primary_key=True, autoincrement=True)
    resposta_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_pesquisa_institucional_resposta.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    curso_id = database.Column(
        database.Integer,
        database.ForeignKey("sigdp_pesquisa_institucional_curso.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nota inteira de 1 a 5 (1=Irrelevante .. 5=Muito relevante)
    nota = database.Column(database.Integer, nullable=False)

    resposta = database.relationship(
        "PesquisaInstitucionalResposta", back_populates="avaliacoes"
    )
    curso = database.relationship("PesquisaInstitucionalCurso")

