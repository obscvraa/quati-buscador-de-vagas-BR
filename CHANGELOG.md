# Histórico de versões

Todas as mudanças relevantes deste projeto são registradas aqui. O formato segue
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões usam
[Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não publicado]

- coleta automática das listagens públicas brasileiras de LinkedIn e Glassdoor;
- atalho independente de candidatura simplificada LinkedIn;
- reaproveitamento dos parsers e normalização de links de candidatura reconhecidos.

- JSearch prioriza apenas links diretos declarados de ATS reconhecidos;
- pesquisa assistida LinkedIn restrita à candidatura simplificada;
- consolidação de links de ATS equivalentes na tabela, priorizando a fonte direta.

- Indeed integrado à coleta automática pela página pública autorizada no robots.txt;
- mensagens de correspondência por cargo e duplicidade separadas de filtros posteriores;
- JSearch opcional com chave cifrada do plano gratuito, sem paginação.

- importação local nativa de registros JobSpy (CSV, JSON, JSONL) e HTML salvo de LinkedIn/Indeed;
- normalização de IDs, links, modalidades, senioridade e remuneração declarada, sem dependências novas.
- coleta automática concorrente por fonte, com até três workers e consultas sequenciais por fonte.

- integração do MCP oficial Gupy e listagem pública alternativa;
- recuperação do conector Sólides pelo endpoint público do portal;
- novo conector Remotar e revisão de seis repositórios externos (cinco acessíveis);

- busca ampla por cargos, com abreviações, flexões e menções na descrição;
- filtros posteriores à coleta, sem mínimo obrigatório de compatibilidade;
- ordenação por relevância e identificação de correspondência no título ou descrição.

- correção do filtro de todas as modalidades e opção explícita para metadados desconhecidos;
- diagnóstico por fonte e persistência dos motivos de descarte no histórico;
- Remotive e Himalayas via APIs públicas, datas de atualização e expiração separadas;
- menos links assistidos selecionados por padrão, códigos HTTP nas falhas e sem fallback
  redundante da API Gupy para HTML;

- seletor gráfico de usuário e navegador antes de iniciar o servidor, inclusive por atalhos;
- novo inicializador `iniciar.sh` para WSL/Linux e abertura explícita do navegador escolhido;

- remoção do Keyring, mantendo senha opcional e chave local;
- usuários locais separados, seleção de Firefox/Edge e configuração inicial guiada;
- integração das APIs Jobicy e Remote OK com elegibilidade geográfica explícita;
- buscas assistidas de LinkedIn, Indeed, Remotive e We Work Remotely;
- filtros finais, deduplicação e separação dos resultados da busca atual do histórico;
- exibição de fonte, data de publicação e falhas de coleta.

## [0.3.0] — 2026-08-21

### Adicionado

- busca livre e busca por perfil com compatibilidade mínima configurada em 70%;
- separação entre fontes automáticas, assistidas e coleta por URL pública;
- menu dividido entre trabalho, perfil, configurações e acompanhamento;
- página própria para Adzuna e catálogo de fontes;
- encerramento direto do app e liberação automática da porta ao fechar a última aba;
- recuperação de acesso por redefinição somente dos cofres privados;
- gerador reproduzível dos assets oficiais em `tools/build_brand_assets.py`.

### Alterado

- projeto, pacote e dados locais migrados de JobHunterBR para Q.U.A.T.I.;
- identidade visual refeita na estética keygen/underground dos anos 2000;
- menu preto e vermelho com assinatura horizontal animada;
- acesso inicial centralizado, sem barra de rolagem, título redundante ou mínimo obrigatório de senha;
- início com desmaterialização orgânica e luz interna, menu com varredura e loading com ciclo real de caminhada;
- caminhada corrigida para as oito poses originais em ordem, sem interpolação generativa;
- tabela de vagas com ações mais legíveis nas duas primeiras colunas;
- documentação de instalação, privacidade, criptografia, fluxo e publicação revisada.
- dependências de manutenção atualizadas, incluindo Streamlit 1.62, pypdf 6.16.1, Ruff 0.16.4,
  Hatchling 1.32 e `setup-uv` 10.0.1.

### Segurança

- perfil, currículos e configurações sensíveis permanecem em cofres locais cifrados;
- o servidor escuta somente em `127.0.0.1`;
- chaves, currículos, bancos, logs e dados pessoais continuam excluídos do Git.
- pypdf atualizado para incluir os limites e a detecção de ciclos das correções de segurança 6.16.x.

[0.3.0]: https://github.com/obscvraa/quati-buscador-de-vagas-BR/releases/tag/v0.3.0
