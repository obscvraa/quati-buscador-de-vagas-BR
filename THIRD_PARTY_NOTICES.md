# Avisos de terceiros

O código do Q.U.A.T.I. é distribuído sob MIT. A marca e os arquivos visuais seguem
`BRAND_ASSET_LICENSE.md`. Dependências permanecem sob suas próprias licenças; seus textos acompanham
os pacotes instalados pelo `uv`.

| Componente direto | Licença |
|---|---|
| Beautiful Soup | MIT |
| cryptography | Apache-2.0 ou BSD-3-Clause |
| geonamescache | MIT; dados GeoNames sob CC BY 4.0 |
| httpx | BSD-3-Clause |
| Loguru | MIT |
| Playwright | Apache-2.0 |
| Pydantic | MIT |
| Pydantic Settings | MIT |
| pypdf | BSD-3-Clause |
| PyYAML | MIT |
| python-docx | MIT |
| Streamlit | Apache-2.0 |

Ferramentas de desenvolvimento: Hatchling, pytest e Ruff usam MIT; Bandit e `pip-audit` usam
Apache-2.0; o `uv` é disponibilizado sob Apache-2.0 ou MIT. Elas não são dependências do aplicativo
em produção.

Os dados geográficos distribuídos por `geonamescache` derivam da base GeoNames:
**GeoNames geographical database © GeoNames**, licenciada sob
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Consulte
[geonames.org](https://www.geonames.org/) para a fonte e os termos.

O Chromium é baixado separadamente pelo Playwright e mantém suas próprias licenças e avisos de
terceiros dentro da distribuição do navegador. O repositório não inclui o binário do Chromium.

Compatibilidade ou links para ferramentas externas não incorporam seu código nem alteram a licença
do Q.U.A.T.I.

Crawl4AI foi apenas avaliado. JobSpy não é dependência de execução; seus formatos, partes do parser e padrão de workers por fonte foram adaptados no QUATI. Consulte a licença abaixo. A leitura de vagas estruturadas
segue o vocabulário público Schema.org `JobPosting`, sem incorporar código do Schema.org.

Descrições e marcas dos portais pertencem a seus titulares. O aplicativo guarda vagas públicas no
computador de quem fez a busca. Não redistribua bases coletadas nem logotipos de terceiros.

## JobSpy (trechos adaptados)

Fonte: https://github.com/speedyapply/JobSpy, commit c1be997b61d6acefec8328f5f56c968ceef7e28a.

MIT License

Copyright (c) 2023 Cullen Watson

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Quem Contrata Ciber (fonte de dados pública)

Fonte: https://github.com/marianabsctba/Quem_Contrata_Ciber — projeto de Mariana BS / Be Safe Academy.
O QUATI lê o catálogo e as vagas publicados; não incorpora nem executa o robô externo.
Licença do projeto consultado:

MIT License

Copyright (c) 2026 marianabsctba

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
