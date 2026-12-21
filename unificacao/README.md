# SIGDP no banco do SIGA

Desde a unificação o SIGDP não tem banco próprio: roda no banco do SIGA.
A migração dos dados e o passo a passo da virada estão no repositório do
SIGA, pasta `unificacao/` (branch `unificacao-sigdp`).

## O que mudou no código

- `DATABASE_URL` aponta para o banco do **SIGA**.
- Tabelas do SIGDP têm o prefixo `sigdp_` (`paf` → `sigdp_paf`). Feito por
  `unificacao/renomear_tabelas.py` (idempotente; rode de novo se entrar
  model novo).
- **Militar** é a ficha do SIGA: o model `Militar` tem os mesmos atributos
  de antes, mas lê e grava em `servidor_publico` (dados pessoais, CPF,
  contato, estado civil, inclusão, naturalidade, dados físicos, ativo) +
  `militar` do SIGA (nome de guerra, posto, quadro, localidade,
  especialidade) + `sigdp_militar` (só o que é do SIGDP). Tipos que convertem
  sozinhos: CPF (com máscara no SIGDP, só números no SIGA), estado civil (id
  no SIGDP, texto no SIGA), bigode (booleano/"Sim"), medidas (texto/número).
  Militar não é excluído (inativa-se no SIGA).
- **Cadastros de apoio** (localidade, especialidade, modalidade, motivo,
  destino) são as tabelas do SIGA; os ids fixos no código foram trocados
  pelos do SIGA. Requer a migração 002 do SIGA (`unificacao/migrar_002_modelo_siga.py`).
- **Posto, quadro e OBM** são as tabelas do SIGA (mesmos ids). Atributos
  mantidos: `Quadro.quadro`/`descricao` → colunas `sigla`/`nomeQuadro`.
- **Login único**: `User` é o perfil do SIGDP (`sigdp_user`), ligado à
  conta do SIGA (`usuario_id`). `user.senha` lê e grava a senha da conta do
  SIGA; se a pessoa tem ficha e ainda não tem conta, a conta do SIGA é
  criada. Sem ficha no SIGA (público externo): a senha fica no SIGDP.
- Civil: `Militar.tipo_servidor_id == 2` (antes era posto 15 "FUNC. CIVIL").
- SQL cru com nome de tabela: `routes/taf.py`, `services/paf_usufruto_service.py` ajustados.
- `utils/sa_serialize.py` usa o nome do atributo (não o da coluna).

## Testes (`unificacao/testes/`)

Rodar na raiz do SIGDP com `DATABASE_URL` do banco unificado:

- `testar_militar_siga.py` — gravações do SIGDP caem na ficha do SIGA (desfaz tudo no fim).
- `testar_ferias_janela.py <id_super> <id_chefe>` — janela de alteração de férias (recria as tabelas da janela: só em banco de teste!).
- `testar_login_unico.py` — senha única SIGA/SIGDP (grava senha de teste: só em banco de teste!).
- `smoke_rotas.py <user_ids> <saida.json>` e `smoke_rotas_militar.py <user_ids> <militar_id> <saida.json>`
  — GET nas rotas; compare o JSON com o do código antigo no banco antigo.
