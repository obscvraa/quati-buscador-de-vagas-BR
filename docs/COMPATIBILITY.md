# Busca e compatibilidade

## Dois modos de pesquisa

**Busca livre** aceita até cinco cargos ou uma expressão de busca. **Cargos do Perfil**
utiliza até cinco cargos salvos, sem exigir os outros campos para pesquisar.

A descoberta consulta variações conhecidas e verifica todos os termos do cargo em uma
janela textual curta no título ou descrição, considerando abreviações e flexões
reconhecidas. Não exige nível, local, modalidade, período ou nota de compatibilidade.
A ordenação por relevância prioriza a correspondência no título.

Os filtros são aplicados apenas à lista de resultados, sem apagar os anúncios coletados.
A pontuação de compatibilidade é calculada localmente; não há corte obrigatório de 70%.

## Fórmula atual

A nota é uma média ponderada, limitada a 100 pontos:

```text
compatibilidade = 35% cargo + 25% senioridade + 25% competências
                  + 15% localização/modalidade
```

Cargo usa famílias profissionais e proximidade textual; competências usam termos profissionais em
comum; localização considera modalidade e distância numa base geográfica offline. A senioridade
também aplica tetos: uma vaga um nível acima fica limitada a 70%; dois ou mais níveis acima, a 45%.
Quando o anúncio omite dados, a explicação indica a incerteza em vez de inventar uma correspondência.

A nota é um indicador de triagem, não uma probabilidade de contratação. O usuário escolhe
a compatibilidade mínima nos filtros; a nota não substitui a leitura do anúncio.

## Bases ocupacionais que podem enriquecer o cálculo

O recurso já funciona sem baixar um repositório externo. Para uma evolução sem modelo generativo,
as melhores fontes avaliadas são:

| Base | Vantagem | Cuidado de integração |
|---|---|---|
| [CBO — Ministério do Trabalho e Emprego](https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/cbo/servicos/downloads) | classificação brasileira oficial de ocupações | ótima para códigos, títulos e sinônimos; não oferece sozinha uma nota detalhada de competências |
| [ESCO — Comissão Europeia](https://esco.ec.europa.eu/en/use-esco) | relaciona ocupações e competências essenciais/opcionais; possui API e downloads em português | precisa de mapeamento entre títulos brasileiros, CBO e ESCO |
| [O*NET Database](https://www.onetcenter.org/database.html) | oferece títulos alternativos, habilidades, tecnologia e avaliações numéricas por ocupação | conteúdo centrado no mercado dos EUA e principalmente em inglês |

Uma próxima versão pode representar Perfil e vaga como vetores de competências e usar
**similaridade do cosseno**, dando mais peso a competências raras e essenciais. A pontuação
ocupacional continuaria separada para não permitir que muitas palavras genéricas compensem um
cargo incompatível. Antes disso, o projeto precisa versionar os dados, documentar licenças e criar
uma tabela CBO ↔ ESCO/O*NET validada para o português do Brasil.

## O que a busca textual significa

- `Segurança da informação` segue como uma frase única no endereço de pesquisa do portal.
- O comportamento do portal pode variar: alguns procuram a frase, outros aplicam as palavras.
- Nas páginas que o próprio Q.U.A.T.I. precisa filtrar, a frase exata tem prioridade; sem ela, o
  app mede a cobertura de palavras relevantes completas.
- Vários cargos são pesquisados individualmente, com limite de cinco para evitar excesso de
  requisições.
