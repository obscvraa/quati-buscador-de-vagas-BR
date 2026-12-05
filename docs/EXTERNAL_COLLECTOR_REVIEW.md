# Revisão de integrações externas — 04/12/2026

Escopo: revisão estática dirigida dos manifests, arquivos de entrada, coletores, rede, armazenamento,
notificações, scripts e licenças dos snapshots abaixo. Os projetos externos foram baixados apenas
para leitura. Nenhum instalador, bot, workflow ou dependência deles foi executado.
Não é auditoria exaustiva de todas as linhas, dependências transitivas ou artefatos distribuídos,
nem certificação de ausência de malware.

| Repositório | Commit analisado | Decisão |
|---|---|---|
| speedyapply/JobSpy | c1be997b61d6acefec8328f5f56c968ceef7e28a | MIT; scraping, proxy rotativo e impersonação TLS; não instalar a biblioteca; reaproveitamento seletivo dos parsers e formatos |
| isramedeiros/find-jobs | 164c480f5d15fb424a5bd81e3c9159ee95b0667e | sem licença explícita; fluxo Telegram e daemon excluídos; implementar interface Remotar de forma independente |
| gupy-io/gupy-skills-candidato | ce295bd1b46887d9f3a881fdb6e083583953cfe8 | MCP oficial somente leitura; usar protocolo diretamente sem copiar skills ou enviar perfil |
| PedroBLS/gupy-search | f5a2d0e3c71c60d8549c163fbe54f865a2e74b09 | MIT; CLI sem dependência runtime; usar endpoint público em Python sem executar Bun |
| mmaxjr/vaga-radar | 986b3840e2186588c4397ad36501648487563391 | MIT; Telegram, geração de página e agenda não importados; usar interface do portal Sólides |
| davidogral/candidatador | indisponível | Git clone e GitHub API retornaram not found; não instalar |

Os padrões revisados não indicaram um payload malicioso evidente nos trechos inspecionados.
JobSpy tem dependências adicionais e utiliza mecanismos de proxy/impersonação, inclusive
uma chave presente no código da interface Indeed. Isso não comprova malware, mas não é
necessário ao novo fluxo. LinkedIn permaneceu assistido; o Indeed foi integrado depois, sob as regras do robots.txt,
sem coletar cookies ou
contornar bloqueios. O importador não foi integrado nesta alteração original. Posteriormente, os formatos
CSV, JSON, JSONL e HTML salvo foram adaptados localmente, sem executar JobSpy.

## Integrações locais

- Gupy MCP: HTTPS fixo, sem redirecionamento, sem proxy ambiente, somente search_jobs,
  sessões em memória, timeouts, validação DNS e links, máximo de cinco páginas de 100
  por termo, sem inferência de identidade de vagas confidenciais. A paginação do servidor
  pode informar total limitado ao tamanho da página; o cliente usa páginas cheias e IDs
  distintos até o limite.
- Gupy Search: interface de listagem pública alternativa acessível pela coleta de URL
  específica. Não há alternância automática para contornar bloqueio do MCP.
- Sólides: interface do próprio portal, máximo de três páginas de 14 por termo, pausa
  entre páginas e filtragem local por cargo; não usa login. Anúncios sem links válidos são ignorados.
- Remotar: até três páginas de 50 registros, pausa entre páginas, somente anúncios ativos,
  links externos de domínios conhecidos. Não consulta páginas externas nem cookies.
  A API não possui contrato público de estabilidade verificado.

Nenhuma API paga, conta, chave, currículo, senha ou sessão autenticada é usada pelos novos conectores.
Termos buscados e metadados de rede são enviados às fontes respectivas. Respostas são dados,
não comandos. URLs e descrições são normalizadas antes de persistir.

## Verificação real

Pesquisa assistente administrativo: Gupy MCP informou 755 no teste com limit=2;
com cinco páginas de 100, 494 anúncios correspondiam ao título. O endpoint alternativo Gupy
retornou 97 anúncios. Sólides: 27 anúncios convertidos, 7 com título correspondente e
2 com menção na descrição. Remotar: 120 anúncios convertidos em três páginas, antes
do filtro por cargo. Números instantâneos, não confirmação individual de disponibilidade.

Referências:
- https://github.com/gupy-io/gupy-skills-candidato
- https://github.com/PedroBLS/gupy-search
- https://github.com/mmaxjr/vaga-radar
- https://github.com/isramedeiros/find-jobs
- https://github.com/speedyapply/JobSpy
- https://github.com/davidogral/candidatador
- https://www.linkedin.com/legal/user-agreement
- https://www.indeed.com/legal
- https://remotar.com.br/termos-de-uso
