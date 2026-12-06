# myPyHarness (Português)

**Versão 1.4.1** · [Baixe a v1.4.1](https://github.com/beothorn/myPyHarness/releases/download/v1.4.1/myPyHarness.zip) · [Baixe a versão mais recente aqui](https://github.com/beothorn/myPyHarness/releases/latest/download/myPyHarness.zip) (um zip de todo o repositório)

**Um *harness* de agente de IA simples: é só soltar numa pasta e usar.**
Python puro, só biblioteca padrão: nada para instalar, sem `pip`, sem executáveis.

🇬🇧 English: [README.md](README.md)

![Interface do myPyHarness com uma planilha, um gráfico de superfície 3D com controle deslizante e equações renderizadas com KaTeX](Screenshot.png)

## Motivação

Alguns computadores não deixam instalar programas nem rodar executáveis, mas ainda permitem rodar Python. Nesses ambientes, a maioria das ferramentas de agente (CLIs, aplicativos desktop, Node/Electron) fica fora de questão.

O myPyHarness é o oposto: alguns arquivos Python que você copia para perto do seu projeto e inicia com `python harness.py`. Ele entra com a sua própria **conta ChatGPT** (o mesmo login do Codex CLI) ou, se preferir, com uma **chave de API da OpenAI**.

## Recursos

- **Soltar e usar.** Copie a pasta, rode um comando. Só precisa de Python 3.8+.
- **Login com ChatGPT.** Um clique no navegador; os tokens ficam na sua pasta de usuário, nunca no projeto.
- **Trabalha dentro de uma pasta que você escolhe.** Qualquer coisa fora dela precisa da sua aprovação explícita, a cada vez, em um diálogo vermelho.
- **Interface no navegador ou terminal.** Uma pequena página local (padrão) ou um chat simples com `--cli`.
- **Escolha de modelo e nível de raciocínio** a partir da lista que a sua conta realmente pode usar, e o botão **Status** mostra quanto dos limites do seu plano você já usou.
- **Respostas ricas.** O modelo responde em HTML e pode montar widgets interativos: blocos estilizados, botões, gráficos SVG, JavaScript. Eles rodam isolados: o código do widget não alcança o app, seus arquivos nem a rede.
- **Visualização científica, offline.** Plotly.js (gráficos científicos, 3D), D3, three.js (3D com complementos), KaTeX (equações e química), math.js (numérica, unidades, matrizes, interpretador de fórmulas) e Jspreadsheet CE (planilha editável com fórmulas) vêm dentro da pasta, então os widgets os usam sem internet. Veja [Bibliotecas incluídas](#bibliotecas-incluídas-offline).
- **Paramétrico por padrão.** O modelo é instruído a montar visualizações com parâmetros ajustáveis (controles deslizantes, campos, listas, um campo para uma fórmula) sempre que fizer sentido, para você mexer nas entradas e ver os resultados mudarem.
- **Arquivos Excel e LibreOffice.** O agente lê arquivos Word, Excel, PowerPoint, LibreOffice e RTF (anexados ou na pasta do projeto) e cria planilhas `.xlsx`/`.ods` (com fórmulas) e relatórios `.docx`/`.odt`. Veja [Arquivos Office e LibreOffice](#arquivos-office-e-libreoffice).
- **Anexe imagens e documentos.** Clique no clipe, solte arquivos no chat ou cole uma imagem. Imagens vão para o modelo como imagens; texto, código, CSV, JSON, DOCX, XLSX, PPTX, ODF e (no melhor esforço) PDF são lidos como texto. Você decide, arquivo por arquivo, se uma cópia também é salva na pasta do projeto.
- **Uma boa caixa de ferramentas.** Listar, ler, buscar, gravar e editar arquivos; tamanho de pastas; busca na web e leitura de páginas; comandos de shell.
- **Você no controle.** Toda gravação, edição, acesso a URL e comando de shell pede confirmação; não existe opção de aprovar tudo automaticamente. Os comandos mostram o comando em si, uma explicação em linguagem simples e a pasta. O agente é informado da sua decisão. Ler, alterar ou executar algo **fora da pasta de trabalho** aparece em vermelho, com um aviso no topo ("O agente quer ler conteúdo, certifique-se de que não é conteúdo sensível").
- **Sessões salvas** a cada resposta, para continuar depois pela tela inicial.
- **Onboarding de `AGENTS.md`.** Em uma pasta sem o arquivo, o agente oferece uma entrevista sobre o projeto e o escreve. Se já existir, uma conversa nova e vazia manda o modelo lê-lo primeiro.
- **Inglês, português do Brasil e alemão.** Escolha o idioma na tela inicial ou no cabeçalho do chat. A escolha fica salva e define o idioma padrão das respostas. Você também pode pedir outro idioma na conversa.
- **Atividade ao vivo.** Clique em **Pensando...** acima da caixa de mensagem para acompanhar solicitações ao modelo, ferramentas, resultados e pedidos de aprovação. Ao final, clique em **Atividade** para consultar o registro.
- **Trechos de código.** Highlight.js colore o código offline, incluindo Dockerfile, Bash, Python, JavaScript, Java, Rust e C.
- **Chat em largura total** com o indicador "Pensando..." enquanto o agente trabalha.
- **Visão limpa ou completa.** O botão **Mostrar comandos** no cabeçalho (ligado por padrão) alterna entre a visão completa, para revisar exatamente o que foi executado, e uma visão limpa só com as mensagens trocadas. Diálogos de permissão que esperam por você sempre continuam visíveis. A escolha fica salva no navegador.

## Começando

1. Copie `harness.py` e a pasta `pyharness/` para o seu computador.
2. Abra um terminal na pasta onde você quer que as sessões sejam salvas e rode:

   ```
   python harness.py
   ```

   (No Windows, `py harness.py` também funciona.) O navegador abre o app.
3. Na tela inicial, escolha o idioma (English / Português (BR) / Deutsch) e depois:
   1. **Conectar com**: escolha *Conta ChatGPT (Codex)* e clique em **Login**, ou escolha *Chave de API da OpenAI*, cole a chave e clique em **Salvar chave** (veja "Usando uma chave de API").
   2. **Escolher diretório**: escolha a pasta do projeto em que o agente pode trabalhar.
   3. **Iniciar**: fica habilitado quando os dois passos estão prontos.
4. Converse. No cabeçalho, troque modelo/nível, use **Status** para ver o uso, **Nova conversa** para recomeçar e **Configuração** para voltar à tela inicial.

As conversas anteriores aparecem em "Sessões anteriores" na tela inicial. Ficam como JSON em `myPyHarnessSessions/`, dentro da pasta de onde você iniciou o programa.

## Opções

| Opção | O que faz |
|---|---|
| `--dir PASTA` | Pré-seleciona a pasta do projeto (no `--cli`, padrão: pasta atual) |
| `--cli` | Chat no terminal em vez da interface web |
| `--model NOME` | Modelo inicial (padrão: o primeiro da sua conta; ou variável `HARNESS_MODEL`) |
| `--effort low\|medium\|high` | Nível de raciocínio inicial |
| `--lang en\|pt_br\|de` | Idioma (a interface web lembra a última escolha; padrão `en`) |
| `--port N` / `--no-browser` | Porta da interface / não abrir o navegador |
| `--provider codex\|openai_api` | Conta ChatGPT (padrão) ou chave de API da OpenAI (a interface web lembra a última escolha) |
| `--login` / `--logout` | Apenas entrar (ou salvar a chave de API) / esquecer as credenciais do provedor escolhido |

## Usando uma chave de API

Em vez de uma conta ChatGPT, você pode usar uma chave de API da OpenAI (cobrada por token na sua conta de API). Escolha *Chave de API da OpenAI* na tela inicial, cole a chave e clique em **Salvar chave**: ela é verificada no servidor e depois gravada em `api_keys.json`, ao lado do `harness.py` (só para o seu usuário; fora do git e do zip da release). **Remover chave** apaga a chave. No terminal, `python harness.py --cli --provider openai_api` pede a chave sem exibi-la. A variável de ambiente `OPENAI_API_KEY` é usada quando não há chave salva. O botão **Status** não mostra limites de uso para uma chave, pois não há o que informar.

Os provedores são plug-ins: cada um é uma classe pequena em `pyharness/providers/` (login, lista de modelos, formato da requisição). Para adicionar outro fornecedor ou um servidor de modelo local basta um arquivo novo e uma linha em `providers/__init__.py`.

## Bibliotecas incluídas (offline)

O modelo sabe que elas existem e como carregá-las, então pedidos como "faça um gráfico com estes dados" ou "mostre uma superfície 3D" funcionam sem rede:

| Biblioteca | Versão | Serve para |
|---|---|---|
| [D3](https://d3js.org) | 7.9.2 | gráficos, mapas, redes, qualquer visualização 2D personalizada |
| [three.js](https://threejs.org) | r187 | cenas 3D, superfícies, nuvens de pontos, moléculas (complementos: controles orbit/trackball, linhas grossas, leitores STL/PLY/OBJ/GLTF/PDB/PCD, superfícies paramétricas, envoltória convexa, mapas de cores, exportadores) |
| [Jspreadsheet CE](https://jspreadsheet.com/) | 5.0.4 | planilha editável com fórmulas, barra de ferramentas e modo escuro |
| [Plotly.js](https://plotly.com/javascript/) | 4.3.1 | gráficos científicos: dispersão/linhas/barras, histogramas, box/violin, mapas de calor, contornos, superfícies, dispersão 3D, subgráficos, barras de erro, animações (+ idioma pt-BR) |
| [KaTeX](https://katex.org) | 0.19.1 | equações tipografadas, e química com mhchem (`\ce{H2O}`) |
| [math.js](https://mathjs.org) | 15.3.0 | interpretador de expressões, unidades, matrizes, números complexos, estatística, derivadas, simplificação simbólica |

Ficam em `pyharness/vendor/` como cópias sem modificação (cerca de 10 MB) e são servidas só para os widgets, nunca baixadas da internet. As licenças (ISC, MIT, Apache-2.0, mais a SIL Open Font License para as fontes do KaTeX) permitem distribuí-las neste repositório e no zip da release; os avisos exigidos estão em [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) e ao lado dos arquivos. Uma ressalva está documentada lá: o plugin de fórmulas do Jspreadsheet não traz arquivo LICENSE (só um cabeçalho "MIT"), e você pode apagar `pyharness/vendor/jspreadsheet/formula.js` se preferir. Os gráficos de geografia e de mapas do Plotly precisam de dados e tiles online, então não funcionam offline; todos os outros tipos funcionam. Downloads de arquivos são bloqueados dentro dos widgets, por isso os botões de download/compartilhar do Plotly ficam de fora. Os widgets também podem carregar outras bibliotecas do cdnjs e do jsDelivr quando a máquina tem internet. Quem mantém o projeto atualiza as cópias com `python tools/vendor_libs.py`.

## Anexos

- **Como:** o clipe ao lado da caixa de mensagem, arrastar e soltar no chat, ou colar uma imagem (Ctrl+V). Até 8 arquivos por mensagem, 10 MB cada, 25 MB no total.
- **Imagens** (PNG, JPEG, GIF, WebP) vão para o modelo como imagens. Imagens maiores que 2000 px são reduzidas no seu navegador antes. Só as 6 imagens mais recentes ficam no contexto da conversa.
- **Documentos** são convertidos em texto no seu computador: texto e código, CSV/JSON/XML/HTML, Word (DOCX), Excel (XLSX), PowerPoint (PPTX), LibreOffice (ODT/ODS/ODP), RTF, e PDF com um leitor de melhor esforço (veja abaixo o que cada formato entrega e seus limites). Documentos longos são cortados (60.000 caracteres cada, 150.000 por mensagem) e você é avisado. Outros tipos de arquivo o modelo não consegue ler; ainda assim podem ser salvos.
- **Salvar:** cada arquivo tem a caixa "Salvar uma cópia na pasta do projeto" (a última escolha é lembrada). As cópias vão para `attachments/` dentro da pasta do projeto, nunca sobrescrevem nada e recebem um nome de arquivo saneado. Arquivos não salvos existem só na conversa.
- **Privacidade:** o conteúdo anexado é enviado ao provedor do modelo como qualquer mensagem, e os anexos não salvos ficam no arquivo da sessão salva, então sessões com imagens podem ficar grandes.

## Arquivos Office e LibreOffice

A **leitura** funciona igual para anexos e para arquivos que já estão na pasta do projeto (o `read_file` do agente os entende):

| Formato | O que o modelo recebe |
|---|---|
| Word `.docx` (também `.docm`, `.dotx`) e LibreOffice Writer `.odt` | texto com títulos `#` e itens `- `, tabelas como linhas separadas por tab, equações linearizadas (`E=mc^(2)`); exclusões rastreadas ficam de fora |
| Excel `.xlsx` (também `.xlsm`, `.xltx`) e LibreOffice Calc `.ods` | cada aba como linhas separadas por tab (primeiras 1.000 linhas, 200 colunas); datas como datas de verdade; precisão numérica completa (não o valor arredondado exibido); fórmulas como seus resultados guardados |
| PowerPoint `.pptx` e LibreOffice Impress `.odp` | texto slide a slide |
| Rich Text `.rtf` | texto, tabelas como linhas separadas por tab |
| `.pdf` | melhor esforço: PDFs com texto (por exemplo, do LaTeX) funcionam; PDFs exportados do Word, do LibreOffice ou de navegadores normalmente embutem fontes parciais e **não podem ser lidos**: peça o `.docx`/`.odt` original, ou anexe as páginas como imagens |

O formato é reconhecido pelo conteúdo, então um arquivo renomeado ainda funciona. Não são suportados: arquivos binários antigos do Office (`.doc`, `.xls`, `.ppt`) e `.xlsb`; você é avisado, com a saída: salve como `.docx`/`.xlsx`/`.pptx` (ou `.odt`/`.ods`/`.odp`), ou converta com o LibreOffice, por exemplo `soffice --headless --convert-to xlsx --outdir saida arquivo.xls` (o agente pode se oferecer para rodar, e você aprova o comando). Imagens, gráficos e formatação dentro dos documentos não são incluídos.

**Escrita:** o agente tem duas ferramentas, e as duas pedem a sua aprovação antes (com uma prévia, e um aviso se o arquivo já existir):
- `write_spreadsheet` cria `.xlsx` ou `.ods` a partir de abas com linhas. Uma célula de texto começando com `=` é uma fórmula em sintaxe Excel (`=SUM(B2:B10)`, `=Medidas!B2*2`); ela é calculada quando você abre o arquivo (e convertida para a sintaxe do LibreOffice no `.ods`). A primeira linha fica em negrito e congelada, e as colunas são dimensionadas para caber.
- `write_document` cria `.docx` ou `.odt` a partir de blocos: título, cabeçalhos, parágrafos, listas com marcadores e numeradas, tabelas, código e quebras de página (texto simples, sem formatação inline nem imagens).

Os dois escritores usam só a biblioteca padrão do Python. Os arquivos foram conferidos em um LibreOffice de verdade (abertos, fórmulas calculadas, e idas e voltas pelas próprias exportações `.docx`/`.odt`/`.xlsx`/`.ods`/`.rtf`/`.doc`/`.xls` dele); os testes unitários repetem essa conferência automaticamente quando o LibreOffice está instalado, e são pulados quando não está. Não foi possível testar no Microsoft Office em si, e o Word e o Excel são mais rigorosos que o LibreOffice, então trate isso como não verificado.

## Segurança

- **Limite de pasta para as ferramentas de arquivo.** Todo caminho é resolvido (links simbólicos, junções, `..`). Caminhos fora da pasta escolhida são recusados, a menos que você aprove aquele acesso específico em um diálogo vermelho; a aprovação vale só para aquela chamada. O código do próprio harness e as sessões salvas continuam somente leitura mesmo assim, e `~/.pyharness` (seus tokens de login) nunca é acessível.
- **Rede.** `fetch_url` só faz GET e bloqueia localhost e endereços privados, inclusive em redirecionamentos.
- **Widgets.** O HTML escrito pelo modelo roda em um iframe isolado servido pelo *outro* nome de host de loopback (`localhost` em vez de `127.0.0.1`), que é uma origem diferente da do app: ele não alcança a página do app, o token nem a API. A CSP bloqueia toda requisição de rede, exceto carregar as bibliotecas incluídas (e cdnjs/jsDelivr), e o widget não pode abrir janelas nem navegar o app. Os scripts podem usar `eval` (o motor de fórmulas do Jspreadsheet precisa); isso não concede nada novo, pois os widgets já executam scripts arbitrários dentro do sandbox.
- **Anexos** são validados (tamanho, quantidade, tipo de imagem pelo conteúdo), nomes de arquivo são saneados, arquivos Office são lidos com proteção contra zip bomb e entidades XML, e as cópias só são gravadas dentro da pasta do projeto.
- **Interface local.** Escuta apenas em `127.0.0.1`, exige um token aleatório por execução e valida o cabeçalho `Host`.
- **Credenciais.** Os tokens de login ficam em `~/.pyharness/auth.json` e as chaves de API em `api_keys.json`, ao lado do `harness.py`. O agente nunca consegue ler nenhum dos dois (as ferramentas de arquivo recusam, as buscas em pastas pulam e comandos de shell que citam esses nomes são recusados); o arquivo de chaves é criado só para o seu usuário e está no `.gitignore`.
- **O que *não* tem sandbox:** comandos de shell. Eles rodam com as suas permissões e podem mexer em qualquer lugar do computador. A única proteção é a sua aprovação: leia o comando em si, não só a explicação. O harness também procura nos comandos caminhos fora da pasta de trabalho e deixa o diálogo vermelho quando encontra, mas isso é feito no melhor esforço (ele não enxerga caminhos que o shell monta na hora): um comando em cor normal não é prova de segurança. Cuidado também com *prompt injection* vindo de páginas da web lidas pelo agente.

## Bom saber

- Sem vínculo com a OpenAI. Login, lista de modelos e status de uso usam o mesmo fluxo e endpoints não documentados do Codex CLI, então podem mudar sem aviso. Use conforme os termos do seu plano.
- Desenvolvido e testado no Linux. Windows é um objetivo, mas ainda não foi exercitado.
- O login precisa da porta `localhost:1455` livre por um minuto.
- As sessões salvas contêm o histórico das conversas e os anexos não salvos: trate-as como privadas (aqui elas estão no `.gitignore`).
- Widgets 3D (three.js, Plotly 3D) precisam de WebGL (uma GPU/driver que o navegador consiga usar); D3, gráficos 2D do Plotly, KaTeX, math.js e a planilha não precisam.

## Desenvolvimento

```
python -m unittest discover -s tests
```

### Versões e releases

A versão fica em `pyharness/__init__.py` (`__version__`, exibida por `python harness.py --version`) e segue o [versionamento semântico](https://semver.org). Uma release é uma tag git `vX.Y.Z` mais uma release no GitHub cujo único arquivo é `myPyHarness.zip`, um zip do repositório naquela tag:

```
git archive --format=zip --prefix=myPyHarness-X.Y.Z/ -o myPyHarness.zip vX.Y.Z
gh release create vX.Y.Z myPyHarness.zip --title "vX.Y.Z" --notes "..."
```

O nome do arquivo é o mesmo em toda release, então o link de "versão mais recente" acima sempre aponta para a mais nova. Antes, atualize `__version__` e a linha de versão no topo dos dois READMEs (um teste confere se batem).

Estrutura: `harness.py` (entrada), `pyharness/` (`auth`, `llm`, `agent`, `tools`, `attachments`, `office`, `server` + `ui.html`, `sessions`, `status`, `i18n`, `vendor/` com as bibliotecas offline), `tools/vendor_libs.py` (manutenção), `tests/`.

## Licença

[Apache License 2.0](LICENSE). As bibliotecas de terceiros incluídas mantêm as próprias licenças: veja [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
