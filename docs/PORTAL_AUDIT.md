# Catálogo e auditoria de fontes

Revisão: 4 de dezembro de 2026.

Este é o catálogo conhecido do projeto, não uma promessa de cobrir todos os sites existentes. Ele
reúne portais brasileiros, agregadores e plataformas de recrutamento já citados ou avaliados. Uma
página pública não autoriza automaticamente sua cópia: a classificação considera documentação,
termos, `robots.txt`, acesso sem conta, estabilidade e limites técnicos.

O Q.U.A.T.I. não contorna login, CAPTCHA, bloqueio, sessão, limite ou API privada. Cookies e contas
do navegador não são usados pelos coletores.

## Modos

- **automática:** a fonte oferece API, feed ou página pública compatível; o app lê apenas anúncios;
- **por URL:** uma vaga ou página específica pode ser importada, sem busca geral;
- **assistida:** o app prepara os filtros e abre o portal, mas não lê os resultados;
- **no navegador:** o endereço oficial fica catalogado, sem automação.

## Busca automática geral

| Fonte | Como funciona | Limite atual |
|---|---|---|
| [Adzuna](https://www.adzuna.com.br/) | [API oficial](https://developer.adzuna.com/overview) com `app_id` e `app_key` próprios | até 50 resultados por consulta; sem chave pública de teste |
| [Gupy](https://portal.gupy.io/job-search/) | pesquisa e quadros públicos de empresas, sem conta | consulta limitada por cargo |
| [Mindsight](https://mindsight.com.br/) | vagas públicas e posições de empresas parceiras | consulta limitada por cargo |
| [Lato Jobs](https://www.latojobs.com/) | vagas públicas de tecnologia no Brasil | consulta limitada por cargo |
| [Vagas.com](https://www.vagas.com.br/) | páginas públicas abertas do portal | consulta limitada por cargo |
| [Empregos.com.br](https://www.empregos.com.br/) | uma página pública de resultados, sem conta ou sub-recursos | uma consulta por cargo |
| [Empregando Brasil](https://empregandobrasil.com.br/) | HTML público; a rota `/api/search` bloqueada não é usada | até três páginas por consulta |
| [Sólides Vagas](https://vagas.solides.com.br/vagas) | endpoint JSON público usado pela página oficial, sem conta | até três páginas de dez vagas por consulta |
| [InHire](https://www.inhire.com.br/produto) | resposta JSON pública de empresas declaradas no YAML | uma consulta por empresa |

## APIs remotas internacionais

| Fonte | Interface | Limites locais |
|---|---|---|
| [Jobicy](https://jobicy.com/jobs) | API oficial de vagas públicas | três páginas por consulta e cache de uma hora |
| [Remote OK](https://remoteok.com/) | feed JSON oficial com atribuição e link original | até 200 anúncios e cache de uma hora |
| [Remotive](https://remotive.com/remote-jobs/api) | API pública para exibição local com fonte e link | cache em memória de seis horas; anúncios com atraso de 24 horas |
| [Himalayas](https://himalayas.app/docs/remote-jobs-api) | API pública de busca por cargo e país | três páginas de até 20 anúncios por consulta; cache em memória de uma hora |

Apenas regiões explicitamente globais, latino-americanas ou brasileiras são aceitas.
Regiões restritas ou indefinidas não são apresentadas como elegíveis ao Brasil.

## Diagnóstico de 4 de dezembro de 2026

Reprodução de busca livre por assistente administrativo, Brasil inteiro, Pleno/Sênior,
todas as modalidades, últimos sete dias, com banco temporário. O filtro anterior rejeitava
modalidades e níveis não informados; com todas as modalidades selecionadas nenhuma modalidade
é exigida. Nível não informado pode ser incluído explicitamente, sem atribuir uma senioridade.
Datas desconhecidas seguem excluídas por padrão quando há período definido.

Depois da correção: 1.006 anúncios recebidos após deduplicação por identificador de cada
coleta; 91 aprovados (20 Empregos.com.br, 35 Empregando Brasil, 13 Mindsight, 23 Himalayas)
antes da deduplicação entre fontes e de outros filtros da interface.
Motivos dos 915 descartes: 845 cargo/palavras, 52 fora do período, 12 data não informada,
6 nível incompatível. Os totais são instantâneos, não garantias de vagas ainda abertas.

Sólides e Vagas.com responderam HTTP 403; o fallback anterior da Gupy respondeu HTTP 404.
O conector Gupy não tenta mais interpretar uma resposta de API recusada como HTML.
Páginas públicas de empresas Gupy continuam independentes.

Himalayas informa a última atualização separadamente da publicação. O campo de expiração
é respeitado, e o anúncio expirado sai da listagem de busca. A integração local preserva
o link da API e a atribuição; não republica os dados para outros agregadores.
Remotive também exige atribuição e veda repasse a sites de terceiros.

### Integrações externas revisadas

- [Jooble Brasil](https://br.jooble.org/api/about): REST API oficial com chave regional;
  o plano gratuito documenta 100 requisições diárias por chave. É candidato para ampliação
  nacional, ainda sem conector ou credencial de teste.
- [LinkedIn](https://www.linkedin.com/legal/user-agreement): o login do candidato não
  autoriza raspagem; a Job Posting API atende integrações autorizadas de publicação.
- [Indeed](https://docs.indeed.com/): plugin Publisher e APIs de parceiros dependem do
  escopo autorizado, não são uma API de busca irrestrita para o candidato.
- [Gupy](https://developers.gupy.io/v2.0): APIs oficiais requerem credenciais da empresa
  cliente; não usar tokens internos do portal de candidatos como API pública.
- JobSpy e serviços de scraping de terceiros não substituem autorização da fonte.
  Não se reutilizam cookies de login, proxies de evasão ou endpoints privados.

## Diagnóstico de 3 de dezembro de 2026

Consulta limitada por analista, antes dos filtros finais: Empregos.com.br (20),
Empregando Brasil (36), Mindsight (60), Lato Jobs (27), InHire (72),
Greenhouse (387), Lever (108), SmartRecruiters (144) e páginas Gupy (17).
Gupy geral, Sólides e Vagas.com recusaram a consulta; Adzuna não tinha credenciais.
Ashby, Recruitee, Workable e Workday não tinham empresas configuradas.
Jobicy retornou 48 vagas elegíveis e três anúncios da amostra estavam ativos
na API de status. O feed Remote OK retornou 100 anúncios, sete com região elegível.
Os números não comprovam a disponibilidade individual de todos os anúncios.
Portais restritos não foram raspados.

## Plataformas com API pública por empresa

Essas fontes não oferecem busca global. O app consulta apenas empresas presentes em
`config/job_sources.yml`, aplica cargo, texto, local, modalidade e PCD localmente e abre a vaga no
site original.

| Plataforma | Interface usada | Situação |
|---|---|---|
| [Greenhouse](https://developers.greenhouse.io/job-board.html) | Job Board API pública, sem autenticação em `GET` | automática |
| [Lever](https://github.com/lever/postings-api) | Postings API pública; até três páginas de 100 anúncios | automática |
| [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) | Job Postings API pública | automática quando houver empresa configurada |
| [SmartRecruiters](https://developers.smartrecruiters.com/docs/endpoints) | Posting API pública com filtro `country=br` | automática |
| [Recruitee](https://docs.recruitee.com/reference/intro-to-careers-site-api) | Careers Site API pública, sem autenticação | automática quando houver empresa configurada |
| [Workable](https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page) | endpoint público de vagas publicadas | automática quando houver empresa configurada |

O catálogo inicial inclui iFood, Grupo QuintoAndar, XP Inc. e Stone no Greenhouse; CI&T no Lever;
Bosch Brasil e SGS Brasil no SmartRecruiters; Share People Hub e Resid Club no InHire. Honda e
Teltec Solutions permanecem como atalhos assistidos da Gupy.

Os testes ao vivo são pequenos e manuais. Uma empresa que remova ou troque o quadro é desativada
até nova validação; o coletor não tenta descobrir identificadores ocultos.

## Busca por URL

| Fonte | Decisão |
|---|---|
| [Sólides Vagas](https://vagas.solides.com.br/vagas) | Além da busca automática, aceita uma vaga individual pública em `/vaga/` ou `/vacancies/`. |
| [Workday](https://www.myworkdayjobs.com/) | Uma página pública informada no painel avançado pode ser lida por HTML estruturado; não há varredura global. |

## Busca assistida

| Portal | Resultado da revisão |
|---|---|
| [LinkedIn](https://www.linkedin.com/jobs/) | Abre a pesquisa de candidatura simplificada (f_AL=true) no navegador do usuário; não usa a API guest para coleta. |
| [Indeed](https://br.indeed.com/) | Atualizado: coleta da página pública de busca permitida pelo robots.txt, com fallback manual em falhas. |
| [We Work Remotely](https://weworkremotely.com/api-terms-and-guidelines) | A API restringe serviços de busca de vagas; autorização necessária para a coleta nesse escopo. |
| [Jobbol](https://www.jobbol.com.br/) | O `robots.txt` aceita páginas de cargos, mas os [termos](https://www.jobbol.com.br/termos-uso) restringem reprodução e testes automatizados receberam HTTP 403. |
| [ProgramaThor](https://programathor.com.br/jobs) | A página aceita filtros, mas as regras publicadas restringem robôs de coleta. |
| [BNE](https://www.bne.com.br/) | Os termos não permitem ferramentas para coletar dados do site. |

## Demais portais catalogados

Essas fontes abrem no navegador. Elas só mudam de modo depois de uma nova revisão e de testes
limitados.

| Grupo | Fontes |
|---|---|
| Emprego geral | BURH, 99jobs, Trabalha Brasil, Catho, beBee, Infojobs, Jooble e Revelo |
| Tecnologia e remoto | GeekHunter, trampos, Vagas Remotas, APInfo e Remotar |
| Estágio e formação | CIEE, Nube e IEL |
| Inclusão | PCD.com.br; o filtro PCD também funciona nas fontes automáticas quando o anúncio declara elegibilidade |
| Outros agregadores | Glassdoor |

Entre as restrições já confirmadas estão: [99jobs](https://99jobs.com/pages/terms),
[PCD.com.br](https://www.pcd.com.br/termos-de-uso),
[trampos](https://www.trampos.co/termos),
[Infojobs](https://www.infojobs.com.br/legal/aviso-legal-para-candidatos__15727.aspx),
[GeekHunter](https://www.geekhunter.com/pt/termos-de-uso) e
[Vagas Remotas](https://vagasremotas.net/termos-e-servicos/). Um `Allow` no `robots.txt` não
substitui os termos do serviço.

## Plataformas catalogadas sem conector

| Plataforma | Estado |
|---|---|
| Personio | Possui feed XML opcional por empresa, mas depende de ativação pelo empregador. |
| Quickin, Abler, Pandapé e Recrutei | As páginas variam por empresa; ainda não há interface pública comum validada. |
| BambooHR | A interface pública não foi validada para o escopo brasileiro. |
| SAP SuccessFactors e Oracle Recruiting | Tenants e rotas variam; permanecem como referências de ATS. |

## Ferramentas externas avaliadas

- [JobSpy](https://github.com/speedyapply/JobSpy) não foi instalado como dependência; formatos de registros e partes do parser foram adaptados
  para importação local. A licença do código não
  concede autorização para raspar LinkedIn, Indeed ou Glassdoor.
- [Crawl4AI](https://github.com/unclecode/crawl4ai) não foi incorporado. Ele duplicaria a camada de
  navegador e adicionaria recursos de proxy e evasão fora do escopo.
- O padrão [Schema.org `JobPosting`](https://schema.org/JobPosting) é lido diretamente pelo app.
Nenhum código desses repositórios foi copiado.

## Filtro PCD

O filtro exige uma declaração explícita como `PCD` ou `pessoa com deficiência` no título ou na
descrição. Sem essa indicação, o app não presume elegibilidade. A escolha vale apenas para a busca
atual e não é gravada no perfil.

## Atualização: Indeed e JSearch

Indeed: consulta somente a página pública de pesquisa no Brasil, com agente QUATI e
validação do robots.txt. Não acessa detalhes individuais, GraphQL, cookies ou proxies.
A paginação observada inclui parâmetros proibidos; não é seguida. A coleta para em
recusas, sem contornar restrições. Teste real: 64 ocorrências, 42 correspondências e
21 anúncios únicos para assistente administrativo.

JSearch: API de agregação opcional, plano gratuito de 200 requisições mensais com limite
rígido declarado pelo fornecedor. Uma consulta por cargo; chave cifrada, sem paginação.
Só são aproveitados links externos marcados como diretos pelo fornecedor, em páginas
de vagas de ATS reconhecidos; a origem declarada é preservada. A cobertura depende
do fornecedor e a autorização de cada portal não foi comprovada. Sem chave de teste,
integração verificada apenas por testes simulados.

## Atualização: listagens públicas de LinkedIn e Glassdoor

O catálogo passa a incluir LinkedIn e Glassdoor como fontes automáticas, consultando
as páginas brasileiras de listagem HTML. Não se usa a API guest, GraphQL privado,
sessões autenticadas, proxies ou redirecionamentos. Um GET por variação, intervalo
mínimo de três segundos por fonte, timeout de 15 segundos e limite de 8 MiB.
Uma recusa ou página não reconhecida interrompe as consultas dessa fonte.
O atalho independente linkedin_easy_apply permanece manual.

Teste real de assistente administrativo: quatro consultas por fonte, 240 ocorrências
LinkedIn e 120 Glassdoor; 134 e 13 correspondências respectivamente, resultando em
85 e 9 IDs únicos. Nenhum cartão observado expôs link direto de ATS reconhecido,
portanto foram preservados os links dos anúncios nos portais. A coleta não confirma
individualmente se os anúncios seguem abertos. Nenhuma autorização formal de
extração dos portais foi obtida; a possibilidade técnica não implica autorização.
A coleta automatizada está sujeita a alterações ou recusas dos serviços.
