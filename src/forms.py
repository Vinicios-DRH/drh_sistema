
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import (FieldList, FloatField, FormField, HiddenField, StringField, PasswordField, SubmitField, BooleanField, SelectField, DateField, IntegerField,
                     MultipleFileField, FileField, DecimalField, TextAreaField, TimeField, SelectMultipleField, widgets)
from wtforms.validators import DataRequired, Length, EqualTo, ValidationError, NumberRange, Email, Optional, InputRequired, Regexp
from src.models import Militar, User, SituacaoConvocacao


TIPO_DECLARACAO_CHOICES = [
    ("positiva", "Positiva (com vínculo)"), ("negativa", "Negativa (sem vínculo)")]

EMPREGADOR_TIPO_CHOICES = [("publico", "Público"), ("privado", "Privado"),
                           ("cooperativa", "Cooperativa"), ("autonomo", "Autônomo")]

NATUREZA_VINCULO_CHOICES = [("efetivo", "Efetivo"), ("contratado", "Contratado"), (
    "prestacao_servicos", "Prestação de serviços"), ("autonomo", "Autônomo")]


def coerce_int_or_none(value):
    if value == '' or value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


class MultiCheckboxField(SelectMultipleField):
    widget = widgets.ListWidget(prefix_label=False)
    option_widget = widgets.CheckboxInput()


class FormMilitar(FlaskForm):
    nome_completo = StringField('Nome do Militar')
    nome_guerra = StringField('Nome de Guerra')
    # Selects opcionais: têm a opção em branco e gravam NULL quando vazios.
    estado_civil = SelectField("Estado Civil", choices=[], coerce=coerce_int_or_none,
                               validators=[Optional()])
    nome_pai = StringField('Nome do Pai')
    nome_mae = StringField('Nome da Mãe')
    posto_grad_id = SelectField('Posto/Graduação', choices=[], coerce=coerce_int_or_none,
                                validators=[Optional()])
    quadro_id = SelectField('Quadro', choices=[], coerce=coerce_int_or_none,
                            validators=[Optional()])
    obm_ids_1 = SelectField('OBM', choices=[], coerce=coerce_int_or_none)
    funcao_ids_1 = SelectField('Função', choices=[], coerce=coerce_int_or_none)
    obm_ids_2 = SelectField('Segunda OBM', choices=[],
                            coerce=coerce_int_or_none)
    funcao_ids_2 = SelectField(
        'Segunda Função', choices=[], coerce=coerce_int_or_none)
    localidade_id = SelectField('Localidade', choices=[], coerce=coerce_int_or_none,
                                validators=[Optional()])
    funcao_gratificada_id = SelectField('Função Gratificada', choices=[], coerce=coerce_int_or_none,
                                        validators=[Optional()])
    transferencia = StringField("Transferência")
    antiguidade = StringField("Antiguidade")
    sexo = StringField("Sexo")
    raca = StringField("Raça")
    data_nascimento = DateField(
        "Data de Nascimento", format='%Y-%m-%d', validators=[Optional()])
    idade_atual = IntegerField("Idade Atual", validators=[NumberRange(0, 120)])
    inclusao = DateField("Inclusão", format='%Y-%m-%d')
    completa_25_inclusao = StringField("Completa 25 anos de inclusão")
    completa_30_inclusao = StringField("Completa 30 anos de inclusão")
    punicao_id = SelectField("Punição", choices=[], coerce=coerce_int_or_none,
                             validators=[Optional()])
    comportamento_id = SelectField("Comportamento", choices=[], coerce=coerce_int_or_none,
                                   validators=[Optional()])
    efetivo_servico = DateField(
        "Efetivo Serviço", format='%Y-%m-%d', validators=[Optional()])
    completa_25_anos_sv = StringField("Completa 25 anos de Serviço")
    completa_30_anos_sv = StringField("Completa 30 anos de Serviço")
    anos = IntegerField("Anos")
    meses = IntegerField("Meses")
    dias = IntegerField("Dias")
    total_dias = IntegerField("Total em dias")
    idade_reserva_grad = StringField("Idade para reserva por Grad.")
    especialidade_id = SelectField("Especialidade", choices=[], coerce=coerce_int_or_none,
                                   validators=[Optional()])
    matricula = StringField("Matrícula", render_kw={
                            "placeholder": "123.456-7 A"})
    rg = StringField("RG", render_kw={"placeholder": "1234"})
    pis_pasep = StringField(
        "PIS/PASEP", render_kw={"placeholder": "123.45678.90-1"})
    cpf = StringField("CPF", render_kw={"placeholder": "123.456.789-01"})
    num_titulo_eleitor = StringField("Número do Título de Eleitor", render_kw={
                                     "placeholder": "1234657890"})
    digito_titulo_eleitor = StringField(
        "Dígito do Título de Eleitor", render_kw={"placeholder": "00"})
    zona = StringField("Zona")
    secao = StringField("Seção")
    situacao = SelectField(
        "Situação",
        choices=[
            ("PRONTO", "PRONTO"),
            ("AGREGADO", "AGREGADO"),
            ("À DISPOSIÇÃO", "À DISPOSIÇÃO"),
        ],
        validators=[Optional()]
    )

    modalidade_id = SelectField(
        "Modalidade",
        choices=[],
        coerce=coerce_int_or_none,
        validators=[Optional()]
    )

    motivo_id = SelectField(
        "Motivo",
        choices=[],
        coerce=coerce_int_or_none,
        validators=[Optional()]
    )
    destino_id = SelectField(
        "Destino",
        choices=[],
        coerce=coerce_int_or_none,
        validators=[Optional()]
    )
    inicio_periodo = DateField(
        "INÍCIO", format='%Y-%m-%d', validators=[Optional()])
    fim_periodo = DateField("TÉRMINO", format='%Y-%m-%d',
                            validators=[Optional()])
    boletim_geral = StringField("Boletim Geral")
    doe = StringField("DOE")
    ltip_afastamento_cargo_eletivo = StringField(
        "LTIP: Afastamento/Cargo Eletivo", default="NÃO")
    periodo_ltip = StringField("Período")
    total_ltip = StringField("Total")
    completa_25_anos_ltip = StringField(
        "Completa 25 anos de serviço com desconto de LTIP")
    completa_30_anos_ltip = StringField(
        "Completa 30 anos de serviço com desconto de LTIP")
    cursos = StringField("Cursos")
    grau_instrucao = StringField("Grau de Instrução")
    graduacao = StringField("Graduação")
    pos_graduacao = StringField("Pós-Graduação")
    mestrado = StringField("Mestrado")
    doutorado = StringField("Doutorado")
    cfsd = StringField("CFSD")
    cfc = StringField("CFC")
    cfs = StringField("CFS")
    cas = StringField("CAS")
    choa = StringField("CHOA")
    cfo = StringField("CFO")
    cbo = StringField("CBO")
    cao = StringField("CAO")
    csbm = StringField("CSBM")
    cursos_ids = MultiCheckboxField(
        "Cursos de Especialização", 
        coerce=int, 
        choices=[], 
        validators=[Optional()]
    )
    cursos_civis = StringField("Cursos Civis")
    endereco = StringField('Endereço', render_kw={
                           "placeholder": "Rua, Avenida, Nº"})
    complemento = StringField('Complemento', render_kw={
                              "placeholder": "Bloco, Apt, Casa"})
    cidade = StringField('Cidade')
    estado = StringField('Estado', render_kw={"placeholder": "Sigla"})
    cep = StringField('CEP', render_kw={"placeholder": "69000-000"})
    celular = StringField("Celular")
    email = StringField("E-mail")
    inclusao_bg = StringField("Inclusão")
    soldado_tres = StringField("Soldado 3")
    soldado_dois = StringField("Soldado 2")
    soldado_um = StringField("Soldado 1")
    cabo = StringField("Cabo")
    terceiro_sgt = StringField("3º Sargento")
    segundo_sgt = StringField("2º Sargento")
    primeiro_sgt = StringField("1º Sargento")
    subtenente = StringField("Subtenente")
    segundo_tenente = StringField("2º TEN")
    publicidade_segundo_tenente = StringField("Publicidade")
    primeiro_tenente = StringField("1º TEN")
    publicidade_primeiro_tenente = StringField("Publicidade")
    cap = StringField("CAP")
    pub_cap = StringField("Publicidade")
    maj = StringField("MAJ")
    pub_maj = StringField("Publicidade")
    tc = StringField("TC")
    pub_tc = StringField("Publicidade")
    cel = StringField("CEL")
    pub_cel = StringField("Publicidade")
    alteracao_nome_guerra = StringField("Alteração de nome de guerra")
    pub_alteracao = StringField("Publicidade")
    local_nascimento = StringField("Local de nascimento", validators=[
                                   Optional(), Length(max=120)])
    altura = DecimalField("Altura", validators=[
                          Optional(), NumberRange(min=0.5, max=2.5)], places=2)
    cor_olhos = StringField("Cor dos olhos", validators=[
                            Optional(), Length(max=40)])
    cor_cabelos = StringField("Cor dos cabelos", validators=[
                              Optional(), Length(max=40)])
    bigode = BooleanField("Possui bigode?")

    medida_cabeca = StringField("Medida da cabeça", validators=[
                                Optional(), Length(max=20)])
    numero_sapato = StringField("Número do sapato", validators=[
                                Optional(), Length(max=10)])
    medida_calca = StringField("Medida da calça", validators=[
                               Optional(), Length(max=20)])
    medida_camisa = StringField("Medida da camisa", validators=[
                                Optional(), Length(max=20)])

    tipo_sanguineo = SelectField(
        "Tipo sanguíneo",
        choices=[
            ("", "-- Selecione --"),
            ("A+", "A+"), ("A-", "A-"),
            ("B+", "B+"), ("B-", "B-"),
            ("AB+", "AB+"), ("AB-", "AB-"),
            ("O+", "O+"), ("O-", "O-"),
        ],
        validators=[Optional()]
    )

    sinais_particulares = TextAreaField("Sinais particulares", validators=[
                                        Optional(), Length(max=255)])
    tatuagem = BooleanField("Possui tatuagem?")
    local_tatuagem = StringField("Local da tatuagem", validators=[
                                 Optional(), Length(max=255)])
    botao_submit = SubmitField('Salvar')
    arquivo = MultipleFileField('Adicionar Boletins Gerais.')

    def validate_nome(self, cpf):
        usuario = Militar.query.filter_by(cpf=cpf.data).first()
        if usuario:
            raise ValidationError('Militar já cadastrado.')


def _coerce_int(v):
    try:
        return int(v) if v not in (None, '', []) else None
    except:
        return None


class FormFiltroMilitar(FlaskForm):
    obm_id_1 = SelectMultipleField(
        'OBMs', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    funcao_id = SelectMultipleField(
        'Funções', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    posto_grad_id = SelectMultipleField(
        'Posto/Grad', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    quadro_id = SelectMultipleField(
        'Quadro', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    especialidade_id = SelectMultipleField(
        'Especialidade', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    localidade_id = SelectMultipleField(
        'Localidade', choices=[], coerce=_coerce_int, validators=[Optional()]
    )

    # NOVO FILTRO
    situacao = SelectMultipleField(
        'Situação',
        choices=[
            ('PRONTO', 'PRONTO'),
            ('AGREGADO', 'AGREGADO'),
            ('À DISPOSIÇÃO', 'À DISPOSIÇÃO'),
        ],
        validators=[Optional()]
    )

    modalidade_id = SelectMultipleField(
        'Modalidade',
        choices=[],
        coerce=_coerce_int,
        validators=[Optional()]
    )

    destino_id = SelectMultipleField(
        'Destino',
        choices=[],
        coerce=_coerce_int,
        validators=[Optional()]
    )


class FormLogin(FlaskForm):
    cpf = StringField('CPF', )
    senha = PasswordField('Senha', validators=[Length(6, 20)])
    lembrar_dados = BooleanField('Lembre-se de mim')
    botao_submit_login = SubmitField('Entrar')


class FormCriarUsuario(FlaskForm):
    nome = StringField('Nome Completo', )
    cpf = StringField('CPF', )
    email = StringField('E-mail', validators=[Email()])
    funcao_user_id = SelectField(
        'Função', choices=[], )
    obm_id_1 = SelectField('OBM 1', choices=[], coerce=coerce_int_or_none)
    obm_id_2 = SelectField('OBM 2', choices=[], coerce=coerce_int_or_none)
    localidade_id = SelectField(
        'Localidade', choices=[], coerce=coerce_int_or_none)
    senha = PasswordField('Senha', validators=[Optional(), Length(6, 20)])
    confirmar_senha = PasswordField('Confirmar Senha', validators=[
                                    Optional(), EqualTo('senha')])
    botao_submit_criar_conta = SubmitField('Salvar')

    # def validate_email(self, email):
    #     # Obtenha o usuário do formulário, se disponível
    #     current_user_id = getattr(self, 'current_user_id', None)
    #     if current_user_id:
    #         usuario = User.query.filter(
    #             User.email == email.data, User.id != current_user_id).first()
    #     else:
    #         usuario = User.query.filter_by(email=email.data).first()

    #     if usuario:
    #         raise ValidationError(
    #             'E-mail já cadastrado. Cadastre-se com outro e-mail ou faça Login para continuar.')


class FormMilitaresDisposicao(FlaskForm):
    posto_grad = StringField('POSTO/GRAD')


class FormMilitarFerias(FlaskForm):
    posto_grad_id = SelectField('Posto/Graduação', choices=[])
    nome_completo = StringField('Nome do Militar')
    matricula = StringField('Matricula')
    quadro_id = SelectField('Quadro', choices=[])
    mes_usufruto = SelectField("Mês de usufruto", choices=[])
    qtd_dias_primeiro_periodo = IntegerField(
        'Quantidade de dias do 1º período de férias')
    primeiro_periodo_ferias = DateField(
        "1º Período de férias", format='%Y-%m-%d', validators=[Optional()])
    fim_primeiro_periodo = DateField(
        "Fim do 1º Período de Férias", format='%Y-%m-%d', validators=[Optional()])
    qtd_dias_segundo_periodo = IntegerField(
        "Quantidade de dias do 2º período de férias")
    segundo_periodo_ferias = DateField(
        "2º Período de férias", format='%Y-%m-%d', validators=[Optional()])
    fim_segundo_periodo = DateField(
        "Fim do 2º Período de Férias", format='%Y-%m-%d', validators=[Optional()])
    qtd_dias_terceiro_periodo = IntegerField(
        "Quantidade de dias do 3º período de férias")
    terceiro_periodo_ferias = DateField(
        "3º Período de férias", format='%Y-%m-%d', validators=[Optional()])
    fim_terceiro_periodo = DateField(
        "Fim do 3º Período de Férias", format='%Y-%m-%d', validators=[Optional()])
    troca_mes_ferias = SelectField(
        "Alteração de mês de usufruto das Férias", choices=[])


def int_ou_none(valor):
    if valor in (None, '', 'None'):
        return None
    return int(valor)


class FormMotoristas(FlaskForm):
    posto_grad_id = StringField('Posto/Graduação')
    nome_completo = SelectField('Nome do Militar', choices=[], coerce=int)
    matricula = StringField('Matricula')
    categoria_id = SelectField('Categoria', choices=[], coerce=int_ou_none)
    obm_id_1 = StringField('OBM 1')
    siged = StringField('SIGED')
    boletim_geral = StringField('Boletim Geral')
    vencimento_cnh = DateField('Vencimento da CNH')
    botao_salvar_motorista = SubmitField('Salvar')
    cnh_imagem = FileField('CNH (Imagem)')


class FormFiltroMotorista(FlaskForm):
    obm_id = SelectField('OBM', choices=[])
    categoria_id = SelectField('Categoria', choices=[], coerce=int_ou_none)
    posto_grad_id = SelectField('Posto/Grad', choices=[], coerce=int_ou_none)
    viatura_id = SelectField('Viatura', choices=[], coerce=int_ou_none)


class FormViatura(FlaskForm):
    prefixo = StringField("Prefixo", validators=[
                          DataRequired(), Length(max=20)])
    placa = StringField("Placa", validators=[Optional(), Length(max=20)])
    marca_modelo = StringField(
        "Marca / Modelo", validators=[DataRequired(), Length(max=100)])
    obm_id = SelectField("OBM", choices=[], validators=[DataRequired()])
    submit = SubmitField("Salvar viatura")


class TabelaVencimentoForm(FlaskForm):
    nome = StringField("Nome da Tabela", )
    lei = StringField("Lei", )
    data_inicio = DateField(
        "Data de Início", format='%Y-%m-%d', )
    data_fim = DateField("Data de Fim", format='%Y-%m-%d',
                         validators=[Optional()])
    posto_grad = SelectField("Posto/Graduação", choices=[])

    # Campos genéricos para um posto, devem ser duplicados dinamicamente no template com base nos postos existentes
    soldo = DecimalField("Soldo", validators=[Optional()])
    grat_tropa = DecimalField("Gratificação de Tropa", validators=[Optional()])
    gams = DecimalField("GAMS", validators=[Optional()])
    valor_bruto = DecimalField("Valor Bruto", validators=[Optional()])
    curso_25 = DecimalField("Espec. 25%", validators=[Optional()])
    curso_30 = DecimalField("Mestre 30%", validators=[Optional()])
    curso_35 = DecimalField("Dout. 35%", validators=[Optional()])
    bruto_esp = DecimalField("Bruto + ESPEC.", validators=[Optional()])
    bruto_mestre = DecimalField("Bruto + MESTRE", validators=[Optional()])
    bruto_dout = DecimalField("Bruto + DOUT.", validators=[Optional()])
    fg_1 = DecimalField("FG-1", validators=[Optional()])
    fg_2 = DecimalField("FG-2", validators=[Optional()])
    fg_3 = DecimalField("FG-3", validators=[Optional()])
    fg_4 = DecimalField("FG-4", validators=[Optional()])
    aux_moradia = DecimalField("Auxílio Moradia", validators=[Optional()])
    etapas_capital = StringField("Etapas Capital", validators=[Optional()])
    etapas_interior = StringField("Etapas Interior", validators=[Optional()])
    seg_hora = DecimalField("SEG Hora", validators=[Optional()])

    motorista_a = DecimalField("Motorista A", validators=[Optional()])
    motorista_b = DecimalField("Motorista B", validators=[Optional()])
    motorista_ab = DecimalField("Motorista AB", validators=[Optional()])
    motorista_cde = DecimalField("Motorista CDE", validators=[Optional()])
    tecnico_raiox = DecimalField("Técnico Raio-X", validators=[Optional()])
    tecnico_lab = DecimalField("Técnico Lab", validators=[Optional()])
    mecanico = DecimalField("Mecânico", validators=[Optional()])
    fluvial = DecimalField("Fluvial", validators=[Optional()])
    explosivista = DecimalField("Explosivista", validators=[Optional()])
    coe = DecimalField("COE", validators=[Optional()])
    tripulante = DecimalField("Tripulante", validators=[Optional()])
    piloto = DecimalField("Piloto", validators=[Optional()])
    aviacao = DecimalField("Aviação", validators=[Optional()])
    mergulhador = DecimalField("Mergulhador", validators=[Optional()])

    submit = SubmitField("Salvar Tabela")


class ImpactoForm(FlaskForm):
    data_inicio = DateField(
        "Data de Início", format='%Y-%m-%d', )
    data_fim = DateField("Data de Fim", format='%Y-%m-%d',
                         )

    posto_origem = SelectField(
        "Posto/Graduação Atual", coerce=int, )
    posto_destino = SelectField(
        "Posto/Graduação da Promoção", coerce=int, )

    efetivo = IntegerField("Efetivo", validators=[
        NumberRange(min=1, max=1000,
                    message="Insira um número entre 1 e 1000")
    ])

    submit = SubmitField("Calcular Impacto")


class ControleConvocacaoForm(FlaskForm):
    classificacao = StringField('Classificação', validators=[Length(max=50)])
    inscricao = StringField('Inscrição', validators=[Length(max=50)])
    nome = SelectField(
        'Nome', choices=[], coerce=int)
    nota_final = StringField('Nota Final', validators=[Length(max=50)])
    ordem_de_convocacao = StringField(
        'Ordem de Convocação', validators=[Length(max=50)])
    apresentou = BooleanField('Apresentou?')
    situacao_convocacao_id = SelectField(
        'Situação da Convocação', coerce=int, )
    matricula = BooleanField('Efetivou Matrícula?')
    numero_da_matricula_doe = StringField(
        'Número da Matrícula (DOE)', validators=[Length(max=50)])
    bg_matricula_doe = StringField(
        'BG Matrícula (DOE)', validators=[Length(max=50)])
    portaria_convocacao = StringField(
        'Portaria de Convocação', validators=[Length(max=50)])
    bg_portaria_convocacao = StringField(
        'BG Portaria de Convocação', validators=[Length(max=50)])
    doe_portaria_convocacao = StringField(
        'DOE Portaria de Convocação', validators=[Length(max=50)])
    notificacao_pessoal = BooleanField('Notificação Pessoal?')
    termo_desistencia = BooleanField('Termo de Desistência Assinado?')
    siged_desistencia = StringField(
        'SIGED da Desistência', validators=[Length(max=50)])
    submit = SubmitField('Salvar')


class FichaAlunosForm(FlaskForm):
    foto = FileField('Foto do Aluno', validators=[
                     FileAllowed(['jpg', 'jpeg', 'png'])])
    nome_completo = StringField('Nome Completo', validators=[
                                Optional(), Length(max=100)])
    nome_guerra = StringField('Nome de Guerra', validators=[
                              Optional(), Length(max=50)])
    idade_atual = IntegerField("Idade Atual", validators=[
                               Optional(), NumberRange(0, 120)])
    cpf = StringField('CPF', validators=[Optional(), Length(max=14)])
    rg = StringField('RG',  validators=[Optional(), Length(max=14)])

    # IMPORTANTES: permitem vazio
    estado_civil = SelectField('Estado civil', choices=[], validators=[
                               Optional()], validate_choice=False)
    pelotao = SelectField('Pelotão',       choices=[], validators=[
                          Optional()], validate_choice=False)
    estado = SelectField('Estado',        choices=[], validators=[
                         Optional()], validate_choice=False)
    categoria_cnh = SelectField('Categoria CNH', choices=[], validators=[
                                Optional()], validate_choice=False)

    nome_pai = StringField('Nome do pai', validators=[
                           Optional(), Length(max=100)])
    nome_mae = StringField('Nome da mãe', validators=[
                           Optional(), Length(max=100)])
    email = StringField('E-mail', validators=[Optional(), Email()])
    telefone = StringField('Telefone para contato', validators=[
                           Optional(), Length(max=15)])
    telefone_emergencia = StringField('Telefone de emergência', validators=[
                                      Optional(), Length(max=15)])

    rua = StringField('Rua', validators=[Optional(), Length(max=200)])
    bairro = StringField('Bairro', validators=[Optional(), Length(max=200)])
    complemento = StringField('Complemento', validators=[
                              Optional(), Length(max=200)])
    estado = SelectField('Estado', choices=[], validators=[
                         Optional()], validate_choice=False)

    formacao_academica = StringField('Formação Acadêmica', validators=[
                                     Optional(), Length(max=200)])
    tipo_sanguineo = StringField('Tipo Sanguíneo e Fator', validators=[
                                 Optional(), Length(max=10)])

    comportamento = SelectField('Comportamento',
                                choices=[('Excepcional', 'Excepcional'), ('Ótimo', 'Ótimo'), ('Bom', 'Bom'),
                                         ('Insuficiente', 'Insuficiente'), ('Mau', 'Mau')],
                                validators=[Optional()], validate_choice=False)

    # AGORA OPCIONAL, com default
    nota_comportamento = FloatField('Nota do Comportamento',
                                    validators=[
                                        Optional(), NumberRange(min=0, max=10)],
                                    default=5.0)

    hospedagem_aluno_de_fora = StringField('Hospedagem (se fora de Manaus )',
                                           validators=[Optional(), Length(max=200)])
    matricula = StringField('Matrícula', validators=[
                            Optional(), Length(max=50)])  # relaxei o max
    botao_submit = SubmitField('Salvar')


class InativarAlunoForm(FlaskForm):
    motivo_saida = SelectField('Motivo da Saída', choices=[
        ('Desistência', 'Desistência'),
        ('Desligamento por Conduta', 'Desligamento por Conduta'),
        ('Motivo de Saúde', 'Motivo de Saúde'),
        ('Outros', 'Outros')
    ], validators=[InputRequired()])
    data_saida = DateField('Data da Saída', validators=[InputRequired()])
    botao_submit = SubmitField('Confirmar Inativação')


class LtsAlunoForm(FlaskForm):
    boletim_interno = StringField("Boletim Interno (BI)", validators=[
                                  InputRequired(), Length(max=50)])
    data_inicio = DateField("Data de Início", validators=[InputRequired()])
    data_fim = DateField("Data de Término", validators=[InputRequired()])
    botao_submit = SubmitField("Registrar LTS")


class RestricaoAlunoForm(FlaskForm):
    descricao = TextAreaField(
        "Motivo/Descrição da Restrição", validators=[InputRequired()])
    data_inicio = DateField("Data de Início", validators=[InputRequired()])
    data_fim = DateField("Data de Término", validators=[InputRequired()])
    botao_submit = SubmitField("Registrar Restrição")


class FormMilitarInativo(FlaskForm):
    nome_completo = StringField('Nome Completo', validators=[DataRequired()])
    nome_guerra = StringField('Nome de Guerra')
    estado_civil_id = SelectField('Estado Civil', coerce=int)
    nome_pai = StringField('Nome do Pai')
    nome_mae = StringField('Nome da Mãe')
    matricula = StringField('Matrícula')
    rg = StringField('RG')
    pis_pasep = StringField('PIS/PASEP')
    cpf = StringField('CPF')
    posto_grad_id = SelectField('Posto/Graduação', coerce=int)
    quadro_id = SelectField('Quadro', coerce=int)
    sexo = SelectField('Sexo', choices=[('M', 'Masculino'), ('F', 'Feminino')])
    data_nascimento = DateField(
        'Data de Nascimento', format='%Y-%m-%d', validators=[Optional()])
    endereco = StringField('Endereço')
    complemento = StringField('Complemento')
    cidade = StringField('Cidade')
    estado = StringField('Estado')
    cep = StringField('CEP')
    celular = StringField('Celular')
    email = StringField('Email')
    modalidade = SelectField('Modalidade', choices=[
        ('A PEDIDO', 'A PEDIDO'),
        ('A BEM DA DISCIPLINA', 'A BEM DA DISCIPLINA'),
        ('DEMITIDO A PEDIDO', 'DEMITIDO A PEDIDO'),
        ('DEMITIDO EX-OFFICIO', 'DEMITIDO EX-OFFICIO'),
        ('EX-OFFICIO', 'EX-OFFICIO'),
        ('FALECIDOS', 'FALECIDOS'),
        ('LICENCIAMENTO', 'LICENCIAMENTO'),
        ('PROC. INVALID. DE ATO', 'PROC. INVALID. DE ATO'),
        ('REFORMA REMUNERADA', 'REFORMA REMUNERADA'),
        ('REFORMA INVALIDEZ', 'REFORMA INVALIDEZ'),
        ('RESERVA ADM', 'RESERVA ADM'),
    ], validators=[Optional()])

    doe = StringField('DOE')
    inativo = BooleanField('Inativo', default=True)
    botao_submit = SubmitField('Salvar')


class IdentificacaoForm(FlaskForm):
    cpf = StringField("CPF", validators=[DataRequired()])
    email = StringField("E-mail",
                        validators=[DataRequired(), Email()])
    submit = SubmitField("Prosseguir")


class TokenForm(FlaskForm):
    token = StringField("Token de Verificação", validators=[
                        DataRequired(), Length(min=6, max=6)])
    submit = SubmitField("Validar Token")


class CriarSenhaForm(FlaskForm):
    senha = PasswordField('Senha', validators=[
                          DataRequired(), Length(min=6, max=20)])
    confirmar_senha = PasswordField('Confirmar Senha', validators=[
                                    DataRequired(), EqualTo('senha')])
    submit = SubmitField('Criar Conta')


class FormCadastroExterno(FlaskForm):
    """Cadastro de conta pro público externo (civil ou militar de outra
    força) se inscrever em Cursos CBMAM — passo único, sem matrícula pra
    confirmar (não existe registro prévio dessa pessoa no sistema)."""
    nome_completo = StringField('Nome completo', validators=[
                                DataRequired(), Length(max=150)])
    cpf = StringField('CPF', validators=[DataRequired()])
    telefone = StringField('Telefone', validators=[
                           DataRequired(), Length(max=20)])
    email = StringField('E-mail', validators=[
                        DataRequired(), Email(), Length(max=100)])
    instituicao_origem = StringField('Instituição de origem', validators=[
                                     DataRequired(), Length(max=150)])

    tipo_pessoa = SelectField('Militar ou civil?', choices=[
        ('CIVIL', 'Civil'),
        ('MILITAR', 'Militar de outra força'),
    ], validators=[DataRequired()])

    # Só obrigatórios quando tipo_pessoa == 'MILITAR' — validados à mão na
    # rota (WTForms não valida condicionalmente por outro campo sem gambiarra).
    forca_id = SelectField('Força', choices=[], validators=[Optional()], coerce=str)
    posto_graduacao = StringField('Posto/Graduação', validators=[
                                  Optional(), Length(max=80)])
    quadro = StringField('Quadro', validators=[Optional(), Length(max=80)])

    senha = PasswordField('Senha', validators=[
                          DataRequired(), Length(min=6, max=20)])
    confirmar_senha = PasswordField('Confirmar Senha', validators=[
                                    DataRequired(), EqualTo('senha')])
    submit = SubmitField('Criar Conta')


class FormPerfilExterno(FlaskForm):
    """Edição do próprio perfil pelo público externo (Cursos CBMAM).

    De propósito NÃO tem campo de CPF, função, OBM ou tipo_pessoa — essa
    pessoa não tem (nem deve ganhar) função/OBM, e se ela é civil ou
    militar de outra força é definido no cadastro e não muda depois (afeta
    elegibilidade de curso e relatório da BM-3). Só existe aqui o que ela
    pode mesmo editar; o servidor nunca lê nada além dos campos declarados
    nesta classe, então não tem "campo extra escondido no POST" que faça
    diferença."""
    nome_completo = StringField('Nome completo', validators=[
                                DataRequired(), Length(max=150)])
    telefone = StringField('Telefone', validators=[
                           DataRequired(), Length(max=20)])
    email = StringField('E-mail', validators=[
                        DataRequired(), Email(), Length(max=100)])
    instituicao_origem = StringField('Instituição de origem', validators=[
                                     DataRequired(), Length(max=150)])

    forca_id = SelectField('Força', choices=[], validators=[Optional()], coerce=str)
    posto_graduacao = StringField('Posto/Graduação', validators=[
                                  Optional(), Length(max=80)])
    quadro = StringField('Quadro', validators=[Optional(), Length(max=80)])

    # Trocar de senha é opcional — só exigidos entre si quando a pessoa
    # realmente preenche algum dos três. senha_atual existe pra impedir que
    # uma sessão comprometida (ex.: cookie roubado) troque a senha sem
    # conhecer a senha de verdade.
    senha_atual = PasswordField('Senha atual', validators=[Optional()])
    nova_senha = PasswordField('Nova senha', validators=[
                               Optional(), Length(min=6, max=20)])
    confirmar_nova_senha = PasswordField('Confirmar nova senha', validators=[
                                         Optional(), EqualTo('nova_senha')])

    submit = SubmitField('Salvar alterações')


# Os valores são os textos gravados no SIGA (servidor_publico), iguais aos do
# cadastro do SIGA. Antes eram códigos (ex.: POS_GRADUACAO) que não batiam com
# o banco: a tela abria sem nada marcado e salvar apagava o valor.
GRAU_INSTRUCAO_CHOICES = [("", "Selecione")] + [(v, v) for v in (
    "Ensino Fundamental Incompleto",
    "Ensino Fundamental Completo",
    "Ensino Médio Incompleto",
    "Ensino Médio Completo",
    "Ensino Superior Incompleto",
    "Ensino Superior Completo",
    "Especialização",
    "Pós-graduação",
    "Mestrado",
    "Doutorado",
    "Pós-doutorado",
)]

RACA_CHOICES = [("", "Selecione")] + [(v, v) for v in (
    "Branca", "Preta", "Parda", "Amarela", "Indígena", "Não declarada",
)]

ESTADO_CIVIL_CHOICES = [
    ("", "Selecione"),
    ("1", "Solteiro(a)"),
    ("2", "Casado(a)"),
    ("3", "União Estável"),
    ("4", "Divorciado(a)"),
    ("5", "Viúvo(a)"),
]

UF_CHOICES = [
    ("", "Selecione"),
    ("AC", "AC"), ("AL", "AL"), ("AP", "AP"), ("AM", "AM"), ("BA", "BA"),
    ("CE", "CE"), ("DF", "DF"), ("ES", "ES"), ("GO", "GO"), ("MA", "MA"),
    ("MT", "MT"), ("MS", "MS"), ("MG", "MG"), ("PA", "PA"), ("PB", "PB"),
    ("PR", "PR"), ("PE", "PE"), ("PI", "PI"), ("RJ", "RJ"), ("RN", "RN"),
    ("RS", "RS"), ("RO", "RO"), ("RR", "RR"), ("SC", "SC"), ("SP", "SP"),
    ("SE", "SE"), ("TO", "TO"),
]

TIPO_SANGUINEO_CHOICES = [
    ("", "Selecione"),
    ("A+", "A+"), ("A-", "A-"),
    ("B+", "B+"), ("B-", "B-"),
    ("AB+", "AB+"), ("AB-", "AB-"),
    ("O+", "O+"), ("O-", "O-"),
]


def strip_filter(valor):
    if isinstance(valor, str):
        valor = valor.strip()
        return valor or None
    return valor


class AtualizacaoCadastralForm(FlaskForm):
    # Formação
    grau_instrucao = SelectField(
        "Grau de instrução",
        choices=GRAU_INSTRUCAO_CHOICES,
        validators=[Optional()]
    )
    graduacao = StringField(
        "Graduação",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )
    pos_graduacao = StringField(
        "Pós-graduação",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )
    mestrado = StringField(
        "Mestrado",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )
    doutorado = StringField(
        "Doutorado",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )

    # Dados pessoais já existentes
    nome_pai = StringField(
        "Nome do Pai",
        filters=[strip_filter],
        validators=[Optional(), Length(max=100)]
    )
    nome_mae = StringField(
        "Nome da Mãe",
        filters=[strip_filter],
        validators=[Optional(), Length(max=100)]
    )
    raca = SelectField(
        "Raça/Cor",
        choices=RACA_CHOICES,
        validators=[Optional()]
    )
    estado_civil = SelectField(
        "Estado civil",
        choices=ESTADO_CIVIL_CHOICES,
        validators=[Optional()]
    )
    data_nascimento = DateField(
        "Data de nascimento",
        format="%Y-%m-%d",
        validators=[Optional()]
    )
    endereco = StringField(
        "Endereço",
        filters=[strip_filter],
        validators=[DataRequired(message="Informe o endereço."), Length(max=100)]
    )
    complemento = StringField(
        "Complemento",
        filters=[strip_filter],
        validators=[Optional(), Length(max=100)]
    )
    cidade = StringField(
        "Cidade",
        filters=[strip_filter],
        validators=[DataRequired(message="Informe a cidade."), Length(max=50)]
    )
    estado = SelectField(
        "UF",
        choices=UF_CHOICES,
        validators=[DataRequired(message="Informe a UF.")]
    )
    cep = StringField(
        "CEP",
        filters=[strip_filter],
        validators=[DataRequired(message="Informe o CEP."), Length(max=20)]
    )
    celular = StringField(
        "Celular",
        filters=[strip_filter],
        validators=[DataRequired(message="Informe o celular."), Length(max=50)]
    )
    email = StringField(
        "E-mail",
        filters=[strip_filter],
        validators=[DataRequired(message="Informe o e-mail."), Email(), Length(max=100)]
    )

    # Novos campos
    local_nascimento = StringField(
        "Local de nascimento",
        filters=[strip_filter],
        validators=[Optional(), Length(max=120)]
    )
    altura = DecimalField(
        "Altura",
        validators=[Optional(), NumberRange(min=0.5, max=2.5)],
        places=2
    )
    cor_olhos = StringField(
        "Cor dos olhos",
        filters=[strip_filter],
        validators=[Optional(), Length(max=40)]
    )
    cor_cabelos = StringField(
        "Cor dos cabelos",
        filters=[strip_filter],
        validators=[Optional(), Length(max=40)]
    )
    bigode = BooleanField("Bigode")
    medida_cabeca = StringField(
        "Medida da cabeça",
        filters=[strip_filter],
        validators=[Optional(), Length(max=20)]
    )
    numero_sapato = StringField(
        "Número do sapato",
        filters=[strip_filter],
        validators=[Optional(), Length(max=10)]
    )
    medida_calca = StringField(
        "Medida da calça",
        filters=[strip_filter],
        validators=[Optional(), Length(max=20)]
    )
    medida_camisa = StringField(
        "Medida da camisa",
        filters=[strip_filter],
        validators=[Optional(), Length(max=20)]
    )
    tipo_sanguineo = SelectField(
        "Tipo sanguíneo",
        choices=TIPO_SANGUINEO_CHOICES,
        validators=[Optional()]
    )
    sinais_particulares = TextAreaField(
        "Sinais particulares",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )
    tatuagem = BooleanField("Tatuagem")
    local_tatuagem = StringField(
        "Local da tatuagem",
        filters=[strip_filter],
        validators=[Optional(), Length(max=255)]
    )

    botao_submit = SubmitField("Salvar atualização cadastral")


class MatriculaConfirmForm(FlaskForm):
    matricula_completa = StringField(
        'Matrícula completa',
        validators=[DataRequired(
            message="Informe sua matrícula."), Length(min=3, max=50)]
    )
    submit = SubmitField('Confirmar')


class RecompensaAlunoForm(FlaskForm):
    natureza = StringField('Natureza', validators=[DataRequired()])
    autoridade = StringField('Autoridade', validators=[DataRequired()])
    boletim = StringField('Boletim', validators=[DataRequired()])
    discriminacao = TextAreaField('Discriminação', validators=[DataRequired()])
    botao_submit = SubmitField('Registrar Recompensa')


class SancaoAlunoForm(FlaskForm):
    natureza = StringField('Natureza', validators=[DataRequired()])
    numero_dias = IntegerField('Número de Dias', validators=[DataRequired()])
    boletim = StringField('Boletim', validators=[DataRequired()])
    data_inicio = DateField('Data de Início', validators=[DataRequired()])
    data_fim = DateField('Data de Término', validators=[DataRequired()])
    discriminacao = TextAreaField(
        'Discriminação/Medidas Aplicadas', validators=[DataRequired()])
    botao_submit = SubmitField('Registrar Sanção')


class VinculoExternoSubForm(FlaskForm):
    empregador_nome = StringField("Empregador", validators=[
                                  DataRequired(), Length(max=150)])
    empregador_tipo = SelectField(
        "Tipo do empregador", choices=EMPREGADOR_TIPO_CHOICES, validators=[DataRequired()])
    empregador_doc = StringField("CNPJ/CPF do empregador", validators=[
        DataRequired(),
        Regexp(r"^\d{11}$|^\d{14}$",
               message="Apenas dígitos (11=CPF, 14=CNPJ).")
    ])
    ltip = SelectField("Está de licença?", choices=[
        ('Sim', 'Sim'),
        ('Não', 'Não'),])
    natureza_vinculo = SelectField(
        "Natureza do vínculo", choices=NATUREZA_VINCULO_CHOICES, validators=[DataRequired()])
    cargo_funcao = StringField(
        "Cargo/Função", validators=[DataRequired(), Length(max=120)])
    carga_horaria_semanal = IntegerField("Carga horária semanal (h)", validators=[
                                         DataRequired(), NumberRange(min=1, max=80)])
    horario_inicio = TimeField("Horário início", validators=[DataRequired()])
    horario_fim = TimeField("Horário fim", validators=[DataRequired()])
    data_inicio = DateField("Data de início", validators=[DataRequired()])


class DeclaracaoAcumuloForm(FlaskForm):
    militar_id = HiddenField()  # chefe/diretor escolhe antes
    ano_referencia = IntegerField("Ano", render_kw={"readonly": True})

    militar_nome = StringField("Militar", render_kw={"readonly": True})
    militar_posto_grad = StringField(
        "Posto/Graduação", render_kw={"readonly": True})
    militar_obm = StringField("OBM", render_kw={"readonly": True})

    tipo = SelectField("Tipo de declaração",
                       choices=TIPO_DECLARACAO_CHOICES, validators=[DataRequired()])
    arquivo_declaracao = FileField(
        "Arquivo da declaração assinada (PDF/JPG/PNG)",
        validators=[FileRequired(), FileAllowed(
            ["pdf", "jpg", "jpeg", "png"], "Envie PDF ou imagem.")]
    )
    observacoes = TextAreaField("Observações (opcional)", validators=[
                                Optional(), Length(max=2000)])

    vinculos = FieldList(FormField(VinculoExternoSubForm), min_entries=1)


class DistribuirAtualizacaoForm(FlaskForm):
    limpeza = SelectField(
        'Limpeza antes de distribuir',
        choices=[
            ('nenhuma', 'Nenhuma (apenas acrescenta faltantes)'),
            ('pendentes', 'Remover pendentes/em edição e redistribuir'),
            ('todas', 'Apagar todas as tarefas e redistribuir do zero')
        ],
        default='nenhuma'
    )
    submit = SubmitField('Distribuir agora')


class FormEsqueciSenha(FlaskForm):
    cpf = StringField("CPF", validators=[DataRequired()])
    botao_submit = SubmitField("Enviar link de recuperação")


class FormResetarSenhaPublica(FlaskForm):
    senha = PasswordField("Nova senha", validators=[
                          DataRequired(), Length(min=6)])
    confirmar_senha = PasswordField(
        "Confirmar nova senha",
        validators=[DataRequired(), EqualTo(
            "senha", message="As senhas precisam ser iguais.")]
    )
    botao_submit = SubmitField("Salvar nova senha")


class FormLicencas(FlaskForm):
    # --- Sessão da Junta: primeiro bloco da tela, ambos obrigatórios ---
    sessao = StringField("Sessão da Junta", validators=[DataRequired()])
    data_sessao = DateField(
        "Data da Sessão",
        format="%Y-%m-%d",
        validators=[DataRequired()]
    )

    militar_id = HiddenField("Militar ID", validators=[DataRequired()])

    militar_nome = StringField("Militar", validators=[
                               Optional()], render_kw={"readonly": True})
    posto_grad_id = StringField(
        "Posto/Graduação", render_kw={"readonly": True})
    quadro_id = StringField("Quadro", render_kw={"readonly": True})
    obm_id_1 = StringField("OBM", render_kw={"readonly": True})

    tipo_licenca = SelectField(
        "Tipo de inspeção",
        choices=[
            ("LTS", "INCAPAZ TEMPORARIAMENTE PARA SERVIÇO (LTS)"),
            ("LTSPF", "LICENÇA PARA TRATAMENTO DE SAÚDE DE PESSOA DA FAMÍLIA (LTSPF)"),
            ("LM", "LICENÇA MATERNIDADE"),
            ("APTO_RESTR", "APTO COM RESTRIÇÕES PARA O SERVIÇO DO CBMAM"),
            ("APTO_RECOM", "APTO COM RECOMENDAÇÕES PARA O SERVIÇO DO CBMAM"),
            ("APTO", "APTO AO SERVIÇO DO CBMAM"),
            ("CURSO", "CURSO"),
            ("TAF", "TAF"),
            ("PROMOCAO", "PROMOÇÃO"),
            ("AGREGADO", "AGREGADO"),
            ("AO", "EXAME DE CONTROLE DE ATESTADO DE ORIGEM (AO)"),
            ("ISO", "PARECER TÉCNICO DE INQUÉRITO SANITÁRIO DE ORIGEM (ISO)"),
        ],
        validators=[DataRequired()]
    )

    # Lido/exibido em LTS, APTO_RESTR e APTO_RECOM. Desmarcado (padrão) já
    # deixa o militar apto ao terminar o prazo, entrando na próxima nota do
    # BG sozinho; marcado exige retorno à Junta pra reavaliação.
    reavaliar_ao_termino = BooleanField(
        "Reavaliar ao término", default=False, validators=[Optional()])

    # Não entra na nota do BG — é só pra estatística de quantas inspeções
    # foram feitas remotamente. Sem marcar, considera-se presencial.
    online = BooleanField(
        "Inspeção on-line", default=False, validators=[Optional()])

    qtd_dias = IntegerField(
        "Quantidade de dias",
        validators=[Optional(), NumberRange(min=1, max=3650)],
        render_kw={"min": 1}
    )

    data_inicio = DateField(
        "A CONTAR DE",
        format="%Y-%m-%d",
        validators=[Optional()]
    )

    data_termino = DateField(
        "TÉRMINO",
        format="%Y-%m-%d",
        validators=[Optional()],
        render_kw={"readonly": True}
    )

    status = SelectField(
        "Status",
        choices=[
            ("LTS", "LTS - INCAPAZ TEMPORARIAMENTE"),
            ("LTSPF", "LTSPF"),
            ("LM", "LICENÇA MATERNIDADE"),
            ("APTO_RECOM", "APTO COM RECOMENDAÇÕES"),
            ("APTO_RESTR", "APTO PARA O SERVIÇO DO CBMAM COM RESTRIÇÃO"),
            ("APTO", "APTO PARA O SERVIÇO DO CBMAM"),
            ("CURSO_APTO", "APTO PARA FINS DE CURSO"),
            ("CURSO_REGIME_ESPECIAL", "REGIME ESPECIAL PARA FINS DE CURSO"),
            ("CURSO_INAPTO", "INAPTO PARA FINS DE CURSO"),
            ("CURSO_OUTRO", "OUTRO RESULTADO PARA FINS DE CURSO"),
            ("TAF_APTO", "APTO PARA O TAF"),
            ("TAF_ALTERNATIVO", "TAF ALTERNATIVO"),
            ("TAF_INAPTO", "INAPTO PARA O TAF"),
            ("PROMOCAO_APTO", "APTO PARA FINS DE PROMOÇÃO"),
            ("PROMOCAO_INAPTO", "INAPTO PARA FINS DE PROMOÇÃO"),
            ("AGREGADO", "AGREGADO"),
            ("AO_HA_RELACAO", "AO - HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("AO_NAO_HA_RELACAO", "AO - NÃO HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("AO_HA_VESTIGIOS", "AO - HÁ VESTÍGIOS ANATÔMICOS/FUNCIONAIS"),
            ("AO_NAO_HA_VESTIGIOS", "AO - NÃO HÁ VESTÍGIOS ANATÔMICOS/FUNCIONAIS"),
            ("ISO_HA_RELACAO", "ISO - HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("ISO_NAO_HA_RELACAO", "ISO - NÃO HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("ISO_HA_RELACAO_SERVICO", "ISO - HÁ RELAÇÃO COM O SERVIÇO"),
            ("ISO_NAO_HA_RELACAO_SERVICO", "ISO - NÃO HÁ RELAÇÃO COM O SERVIÇO"),
        ],
        validators=[Optional()]
    )

    # Resultado das inspeções pontuais (CURSO / TAF / PROMOÇÃO). O select da
    # tela é remontado por JS conforme o tipo escolhido; por isso as choices
    # aqui carregam todos os resultados possíveis e a validação do subconjunto
    # certo é feita na rota (services.junta_medica.resultado_valido).
    resultado_inspecao = SelectField(
        "Resultado da inspeção",
        choices=[
            ("CURSO_REGIME_ESPECIAL", "REGIME ESPECIAL"),
            ("CURSO_APTO", "APTO"),
            ("CURSO_INAPTO", "INAPTO"),
            ("CURSO_OUTRO", "OUTRO"),
            ("TAF_APTO", "APTO"),
            ("TAF_ALTERNATIVO", "ALTERNATIVO"),
            ("TAF_INAPTO", "INAPTO"),
            ("PROMOCAO_APTO", "APTO"),
            ("PROMOCAO_INAPTO", "INAPTO"),
            ("AO_HA_RELACAO", "HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("AO_NAO_HA_RELACAO", "NÃO HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("AO_HA_VESTIGIOS", "HÁ VESTÍGIOS ANATÔMICOS OU FUNCIONAIS DO ACIDENTE SOFRIDO"),
            ("AO_NAO_HA_VESTIGIOS", "NÃO HÁ VESTÍGIOS ANATÔMICOS OU FUNCIONAIS DO ACIDENTE SOFRIDO"),
            ("ISO_HA_RELACAO", "HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("ISO_NAO_HA_RELACAO", "NÃO HÁ RELAÇÃO DE CAUSA E EFEITO"),
            ("ISO_HA_RELACAO_SERVICO", "HÁ RELAÇÃO DE CAUSA E EFEITO ENTRE AS CONDIÇÕES INERENTES AO SERVIÇO"),
            ("ISO_NAO_HA_RELACAO_SERVICO", "NÃO HÁ RELAÇÃO DE CAUSA E EFEITO ENTRE AS CONDIÇÕES INERENTES AO SERVIÇO"),
        ],
        validators=[Optional()],
        validate_choice=False
    )

    # Texto livre quando resultado_inspecao == CURSO_OUTRO.
    resultado_detalhe = StringField(
        "Qual o resultado?", validators=[Optional()])

    # AO / ISO: referência da portaria (texto livre) e data em que foi
    # publicada — sai por extenso na nota do BG. `data_acidente` só é usada
    # pelo ISO, e só nos resultados que tratam de um acidente específico.
    portaria = StringField("Portaria", validators=[Optional()])
    data_publicacao = DateField(
        "Data de Publicação",
        format="%Y-%m-%d",
        validators=[Optional()]
    )
    data_acidente = DateField(
        "Data do Acidente",
        format="%Y-%m-%d",
        validators=[Optional()]
    )

    # Curso da inspeção "CURSO": vem do catálogo (`curso`) ou, quando o
    # operador escolhe "Outros", do texto digitado em curso_outro.
    curso_id = SelectField(
        "Qual o curso?",
        choices=[],
        validators=[Optional()],
        validate_choice=False
    )
    curso_outro = StringField(
        "Outro curso (informe o nome)", validators=[Optional()])

    numero_bg_curso = StringField("Número do BG", validators=[Optional()])
    data_extenso_curso = StringField(
        "Data por extenso",
        validators=[Optional()]
    )

    # Restrições marcadas no parecer (checkboxes) — os ids vêm no request como
    # lista, por isso são lidos direto do request.form na rota.
    restricao_outra = StringField(
        "Outra restrição (informe)", validators=[Optional()])

    observacao = TextAreaField("Observações", validators=[Optional()])

    botao_submit = SubmitField("Registrar")


class FormObm(FlaskForm):
    """Cadastro de OBM. A tabela `obm` é a do SIGA (fonte única): sigla e
    nome são únicos lá, e a checagem de repetidos fica na rota."""
    sigla = StringField("Sigla", validators=[
        DataRequired(message="Informe a sigla."), Length(max=100)])
    nome = StringField("Nome da OBM", validators=[Optional(), Length(max=100)])
    cidade = StringField("Cidade", validators=[Optional(), Length(max=100)])
    endereco = StringField("Endereço", validators=[Optional(), Length(max=200)])
    botao_submit = SubmitField("Adicionar OBM")
