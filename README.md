# Bem-te-vi: catálogo de fotos

Sugere a espécie das aves (e, com os módulos, de outros bichos, plantas e fungos) nas suas fotos e grava
a espécie confirmada como tag no XMP, o formato padrão que os programas de fotos leem. Tudo roda no seu
computador, com modelos abertos: o YOLO acha o que há na foto e o BioCLIP 2 sugere a espécie, usando a
lista de espécies esperadas para o estado onde a foto foi tirada (Brasil).

Você só confirma: um clique (ou `Enter`) por foto, ou uma sequência inteira de uma vez.

> **Novo na versão 2:** outros grupos além das aves (mamíferos, répteis, anfíbios, peixes, insetos,
> aracnídeos, outros invertebrados, plantas e fungos), pessoas (rostos, com o nome gravado no `.xmp`, família
> e grupos), coisas (objetos e cenas) e estrelas automáticas. São módulos: escolha na instalação ou
> depois, em ⚙ Configurações. Quem tem a versão 1 instala por cima: pastas e confirmações continuam.

*Species suggestions (birds, other animals, plants, fungi) for your photo folders (Brazil), confirmed
by you and written as standard XMP tags. Runs locally on Windows and Linux. Interface in Portuguese.*

## Segurança das suas fotos

- **O conteúdo das fotos nunca é alterado** (RAW como CR3, NEF, ARW… e também JPG). As tags e
  as estrelas vão para o arquivo `foto.xmp` ao lado de cada foto. Só muda o nome ou o lugar de
  uma foto quando você pede (renomear, mover, deletar), e o `.xmp` vai junto.
- O programa só grava o que você decide: ao confirmar a ave, dar estrela ou marcar o local, a tag
  vai na hora para o `.xmp`.
- Desfazer uma confirmação devolve as tags de ave que a foto tinha antes.
- As fotos não saem do computador. A internet é usada para baixar, uma vez, os modelos e as listas
  públicas que faltarem (GBIF, IBGE) e só quando você pede: "Verificar atualização" e "🌐 Pesquisar na
  internet" (vai só o nome da espécie, nunca a foto).
- **Pessoas**: os rostos são comparados no próprio computador. Os dados deles ficam só na pasta `catalogo`
  (e na cópia de segurança, na pasta que você escolher).

## Instalar (Windows 10 ou 11, 64 bits)

Baixe o [`Bem-te-vi-instalador.exe`](https://github.com/joaocarlosjkl/bem-te-vi/releases/latest/download/Bem-te-vi-instalador.exe)
(~42 MB; todas as versões ficam na página [Releases](https://github.com/joaocarlosjkl/bem-te-vi/releases)) e rode.
Ele não pede senha de administrador e instala só para o seu usuário. Já vem com o Python e
o ExifTool.

O instalador ainda não tem assinatura digital, então o Windows pode mostrar "O Windows protegeu
o computador". Para continuar: **Mais informações → Executar assim mesmo**.

Logo depois de copiar os arquivos, uma segunda janela baixa só as bibliotecas (PyTorch etc.). Se faltar
o runtime do Visual C++ no Windows, ele é baixado do site da Microsoft (o Windows pede permissão). Se a
internet cair nessa parte: menu Iniciar > Bem-te-vi > "Reparar instalação".

O resto baixa **com o programa já aberto**, das fontes oficiais, com o progresso no topo da tela:
primeiro o reconhecimento (YOLO11 e BioCLIP 2, 1,9 GB, uma vez só) e depois os módulos que você marcou
na instalação, um por vez. Enquanto isso já dá para ver e organizar as fotos; para identificar, espere o
reconhecimento terminar. Se fechar o programa ou a internet cair, ele continua quando for aberto de novo.
Com tudo baixado, o programa funciona sem internet.

Precisa de uns 5 GB livres, mais até 4,6 GB se você escolher todos os módulos. Não precisa de placa de vídeo.

Ao desinstalar, sai tudo o que foi baixado; a pasta `catalogo` (suas decisões) fica.

## Instalar (Linux, 64 bits)

Baixe o [`Bem-te-vi-instalador-linux.sh`](https://github.com/joaocarlosjkl/bem-te-vi/releases/latest/download/Bem-te-vi-instalador-linux.sh)
(~51 MB) e rode num terminal:

```
bash ~/Downloads/Bem-te-vi-instalador-linux.sh
```

(Se a sua pasta de downloads tiver outro nome, ajuste o caminho.) Ele instala só para o seu usuário, sem senha,
e já vem com o Python e o ExifTool. No terminal você escolhe os módulos, ele baixa as bibliotecas e cria o
atalho **Bem-te-vi** no menu de programas; o reconhecimento e os módulos baixam depois, com o programa aberto,
como no Windows.

- **Sistema**: processador x86_64 e glibc 2.34 ou mais nova (Ubuntu 22.04, Debian 12 ou mais novos). Testado no
  Ubuntu 26.04; nas outras distribuições deve funcionar, mas ainda não foi testado.
- Se faltar alguma biblioteca do sistema, o instalador mostra o comando para instalar (apt, dnf, pacman ou zypper)
  e pergunta se pode rodar: só aí pede a senha. Sem elas, o Bem-te-vi abre no navegador.
- O programa fica em `~/.local/share/bem-te-vi/programa` e o catálogo em `~/.local/share/bem-te-vi/catalogo`.
- Consertar ou tirar: "Bem-te-vi: reparar instalação" e "Bem-te-vi: desinstalar", no menu de programas. O catálogo
  (suas decisões) fica.
- Só no Windows: arrastar fotos para fora do programa. No Linux, use "Copiar a foto".

### Para desenvolver (a partir do código)

Precisa do [Python](https://www.python.org/downloads/) 3.13 (a mesma versão que vai no instalador)
e do [ExifTool](https://exiftool.org/).

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-lock.txt --extra-index-url https://download.pytorch.org/whl/cpu
```

(No Linux: `python3.13 -m venv .venv`, `source .venv/bin/activate` e o mesmo `pip install`.)

(`requirements-lock.txt` tem as versões exatas usadas no instalador; `requirements.txt`, só as mínimas.)

Na primeira execução o programa baixa os modelos e as listas. Para montar o instalador:
`powershell -ExecutionPolicy Bypass -File instalador\montar.ps1` (precisa do Git e do
[Inno Setup 6](https://jrsoftware.org/isinfo.php); o resultado fica em `build\`). O do Linux: `python instalador/montar_linux.py`.

## Usar

Abra pelo atalho **Bem-te-vi** do menu Iniciar: o programa abre na sua própria janela. (A partir
do código, `Bem-te-vi.bat` abre a mesma tela no navegador, ou `pythonw janela.pyw` na janela.)

1. **"+ Adicionar pasta"** no menu da esquerda e clique numa pasta. As fotos aparecem logo, na
   mesma tela de sempre (foto grande, miniaturas embaixo, `G` para a grade).
2. **Identificar**: botão na tela, ou botão direito na pasta. Antes de começar, você escolhe o
   estado e a cidade. Dá para pausar; pedir outra pasta enquanto uma roda põe a nova numa fila.
3. **Confirmar**: escolha a espécie (`Shift`+`1`–`3`, ou ✓ na sugestão) e `Enter`.
   A espécie é gravada na hora, e também as estrelas e o local que você marcar.
4. Enquanto usa, deixe fechados os outros programas de fotos e pausada a sincronização da nuvem
   (OneDrive, Google Drive…). Se um programa de fotos estiver aberto, nada é gravado: feche-o e clique
   em "⚠ não gravada(s)". Depois, no seu programa de fotos, peça para ler de novo os metadados da pasta.

`F1` (ou o botão "?") abre a ajuda; "Como usar" mostra o passo a passo e as teclas.

**Atualizar**: "🔄 Verificar atualização", na Ajuda ou na tela de boas-vindas. Se houver versão nova,
o programa baixa o instalador, confere, fecha e abre a instalação (suas fotos e o catálogo ficam
como estão).

### Na tela

- **Abas da esquerda** (🐾 Animais, 🌿 Plantas, 🍄 Fungos, 👤 Pessoas, 🏷 Coisas): as marcações de **todas as pastas** numa tela só, agrupadas
  pela espécie sugerida, da menos certa para a mais certa. Cada ave tem ✓ confirmar (`Enter`),
  ✗ rejeitar (`R`: vai para "Não identificados", para escolher a espécie certa depois) e ⊘ ignorar
  (`I`: tira a marcação); na caixa do nome dá para trocar a espécie (só as do estado da foto). Seleção com
  `Ctrl`/`Shift`+clique ou pelo nome do grupo, para decidir várias de uma vez. "Não identificados"
  reúne as rejeitadas, as de grupo incerto e as sugestões abaixo de um limite que você escolhe. Botão direito: o mesmo menu
  da foto (com "Abrir a foto"); com várias selecionadas, o mesmo menu da grade. Cada aba fica guardada: voltar a ela é na hora.
- **Pessoas**: rostos achados nas fotos. Rosto sem nome mostra os nomes prováveis (pelo rosto, as
  pessoas da pasta e as que mais aparecem), cada um com ✓ (1 clique); digitar o nome e `Enter` também confirma.
  Na aba Pessoas, os rostos sem nome vêm em grupos de rostos parecidos ("Pessoa 1", "Pessoa 2"…): dando o nome
  a um rosto do grupo, os outros passam a sugerir esse nome (para confirmar depois), também na foto aberta.
  Botão direito no nome (aba Pessoas): ficha com nome (trocar troca em todas as fotos), pai, mãe, cônjuge,
  criado também por e grupos. A 🌳 Árvore da família se monta sozinha: em "Família de:" escolha a pessoa
  (cada cartão diz o parentesco com ela; quem criou sem ser pai/mãe de sangue tem a linha tracejada),
  "📷 Ver as fotos desta família" mostra as fotos de quem está na árvore e o ＋ no cartão acrescenta pai, mãe ou cônjuge. Em 🎨 dá para trocar o desenho da árvore: Clássico, Leque, Árvore ilustrada, Álbum antigo, Constelação ou Compacto (para imprimir ou salvar em PDF). Pessoas já marcadas antes no `.xmp` (por outros programas) são lidas ao abrir a pasta.
- **Bichos de estimação**: com a espécie confirmada, botão direito na marcação → "🐾 Nome do bicho de
  estimação" (vai para a foto como `Pets|Nome`). Bicho parecido com um pet que já tem nome: "🐾 Parece: Nome" no painel.
- **[E] e [I]** junto do nome: espécie exótica (não nativa do Brasil) ou invasora.
- **Abas da direita**: 🏷 Classificação (espécie, estrelas, tags) e 📝 Metadados (autor, copyright,
  título, legenda e lugar da foto, ou de todas as selecionadas na grade). Para só ver os metadados:
  o bloco 📝 Metadados no fim da aba Classificação. Seu nome como autor padrão: ⚙ Configurações.
- **Sequências**: fotos seguidas da mesma ave (até 20 s entre uma e outra e recortes
  parecidos) formam uma sequência; a sugestão usa todas juntas e `Shift+Enter` confirma todas.
- **Sem certeza da espécie** (abas da esquerda): na faixa do grupo, Gênero, Família, Ordem, Classe ou Filo
  confirma só até esse nível. Os nomes podem ser selecionados com o mouse e copiados (`Ctrl+C` ou botão direito).
- **Confirmar um grupo inteiro** (abas da esquerda, ex.: Animais): o botão ✓ ao lado do nome do
  grupo (ex.: Lavadeira-mascarada, 61 itens) confirma todos de uma vez, depois de perguntar.
- **Várias aves na mesma foto**: até 10 aves por foto, cada uma com a sua espécie. Botão direito
  na foto: "Identificar de novo esta foto" (mais sensível; com várias fotos selecionadas na grade, "Identificar de novo N fotos") ou "Incluir marcação" (arraste um quadrado sobre a ave);
  sobre um quadrado: "Apagar marcação". "✓ Confirmar as N aves desta foto" (no painel) confirma
  todas de uma vez. `H` (ou ▢ no canto, com a cor da situação da foto) esconde as marcações.
- **Zoom**: roda do mouse sobre a foto (até 8×, na resolução original); arraste para mover,
  duplo clique volta.
- Depois do ✓, vai sozinho para a próxima foto da pasta (ou do filtro) (dá para desligar em ⚙ Configurações).
- **Grade** (`G`): todos os recortes, seleção como no Explorer (`Ctrl`/`Shift`+clique),
  confirmar várias de uma vez, "Só pendentes".
- **Estrelas**: `1`–`5` (`0` tira). Lê as estrelas que já existem (do XMP ou de
  dentro da foto) e grava nos campos de estrelas mais usados.
- **Bandeira e cor**, nos mesmos campos do .xmp que os programas de fotos usam: bandeira `P` escolhida,
  `X` rejeitada, `U` tira; cor `6`–`9` (vermelho, amarelo, verde, azul) ou clique (também roxo). Em ⚙ → Fotos
  dá para escrever o que cada cor quer dizer (ex.: roxo = publicar).
  Filtros de bandeira e cor na busca. As teclas seguem as dos programas de fotos: números = estrelas e cor;
  `Shift`+número = espécie (sugestões `1`–`3`, recentes `5`–`9`); `/` digita outra espécie; `E` volta para uma foto.
- **✗ Rejeitar** (`R`, vai para "Não identificados", na aba Animais) e **⊘ Ignorar** (`I`, tira a marcação;
  botão direito na foto traz de volta), também na etiqueta da ave na foto. **⚠ Dúvida** (`?`): marquei, mas pode estar errado; para achar depois, filtro "Dúvida" na busca.
- Foto com várias marcações fica **pendente** até todas as de bichos e plantas terem decisão (rosto sem nome não conta); na grade aparece "+N a confirmar".
- Foto sem nenhuma marcação não precisa de nada: não fica pendente. Se faltou algo, botão direito na foto → **✏️ Incluir marcação** (ou **👤 Incluir marcação de pessoa**).
- **Busca e filtros**: `tuim`, `Psittacidae`, `pardal e rolinha` (as duas na mesma foto),
  `beija-flor em Leandro Ferreira` (espécie + local), tipo de arquivo (RAW, JPG, vídeos, áudios),
  estrelas ≥ = ≤, situação (confirmadas ou pendentes), **2+ espécies** (fotos com duas ou mais
  espécies diferentes); nesta pasta ou no catálogo todo. Sem resultado, a tela diz
  "Nenhuma foto encontrada".
- **Classificação no cabeçalho**: a marcação escolhida aparece como `Aves › Passeriformes › Tyrannidae ›
  Megarynchus › Neinei`; clicar num nível mostra só as fotos com ele (clicar de novo tira o filtro).
  Fotos sem confirmação entram pela espécie que aparece escolhida nelas. Vale também nas abas Animais, Plantas e Fungos.
- **Incluir subpastas** (⧉ no menu): mostra juntas as fotos da pasta e das subpastas.
- **Pastas** (botão direito no menu): nova pasta, renomear pasta, local. Para mover, arraste a
  pasta, ou as fotos (na grade, todas as selecionadas), para outra pasta do menu. A foto leva
  junto o `.xmp`, a espécie e as estrelas. Também para outro disco: aí tudo é copiado, conferido
  e só então apagado do lugar antigo (demora mais).
- **Copiar** (botão direito na foto): o arquivo original, ou como JPG (de um RAW, o JPG que a
  própria câmera guarda dentro dele), para colar em outro programa ou pasta.
- **Arrastar para fora**: arraste a miniatura (na grade, todas as selecionadas) para uma página da internet,
  um e-mail ou uma pasta do Explorer: vai uma cópia, o original fica no lugar. JPG vai o próprio arquivo;
  RAW vai em JPG. Só na janela do programa instalado, não no navegador.
- **Colar** (botão direito na pasta → "Colar aqui", ou `Ctrl+V` com a pasta aberta): copia para a
  pasta as fotos copiadas (no Explorer ou pelo "Copiar a foto"), com o `.xmp`; nada é substituído
  (nome repetido ganha `_2`).
- **🏷 Tags desta foto** (fim do painel da direita): as tags que a foto tem.
- **Aparência**: escuro, claro ou igual ao Windows (⚙ Configurações).
- **Fotos editadas em outro programa de fotos** (⚙ Configurações → Fotos, escolha o catálogo `.lrcat` dele): a
  foto aparece com as edições (cor, corte, endireitar), pela prévia que esse programa guarda, quando ela está em dia.
  A parte cortada fica escura e as marcações continuam no lugar. "Copiar como JPG" leva a editada (com a prévia
  pequena, o menu oferece a editada menor ou a original). Só leitura: nada muda no outro programa; a identificação
  continua usando a original.
- **Vídeos e áudios**: os vídeos da pasta aparecem entre as fotos, pela hora, e tocam no lugar da
  foto; o selo 🎞 abre todos os vídeos e áudios juntos (um por vez ou grade), tocados dentro do programa.
  "Mover vídeos e áudios para subpastas" (botão direito na pasta) move esses arquivos para as subpastas `Vídeos` e `Áudios`.
- **Renomear fotos** (botão direito na pasta): `data_hora` + seu texto + marca da câmera, ex.:
  `20260328_131640_leandro_ferreira_Canon.CR3`, com prévia. No lugar do texto pode ir o nome
  popular da ave confirmada (até 15 letras): `20260328_131640_João-de-barro_Canon.CR3`.
  Os XMP vão junto.
- **Deletar fotos**: botão direito na foto ou `Del`; na grade, todas as selecionadas. Vão, com o `.xmp`,
  para a subpasta `Descartadas` ou para a Lixeira do Windows (escolha em ⚙ Configurações, onde também dá
  para desligar a pergunta). Para trazer de volta: abra "Descartadas", botão direito na foto →
  "↩ Restaurar".
- **Deletar pasta** (botão direito numa subpasta): a pasta inteira vai para a Lixeira do Windows, com tudo o que
  está nela. Antes o programa mostra o que sai e pergunta. Restaurada da Lixeira, volta com as marcações.
- **Desfazer**: `Ctrl+Z` desfaz uma confirmação.
- **🔍 Identificar** numa pasta já identificada (botão direito na pasta): pergunta se mantém ou apaga as confirmações
  da pasta. Apagando, as fotos voltam a ficar pendentes e a espécie sai também do `.xmp`
  (estrelas, local e marcações à mão ficam).
- **Cópia de segurança** (⚙ Configurações): escolha uma pasta (de preferência em outro disco ou na
  nuvem) e o programa guarda lá, uma vez por dia, o que sabe das suas fotos: confirmações, marcações,
  locais, lista de pastas (um arquivo pequeno; as fotos não vão). Para trazer de volta, por exemplo
  depois de formatar o computador: instale, ⚙ → "Restaurar uma cópia". Se as fotos estiverem em
  outro lugar, o programa pergunta onde estão agora. Prévias e recortes são refeitos das fotos.

Os arquivos de trabalho (prévias, recortes, sugestões, decisões) ficam em `catalogo/`, dentro
da pasta do programa (no Linux, em `~/.local/share/bem-te-vi/catalogo`). Nas pastas de fotos só entra o `foto.xmp`
(e a subpasta `Descartadas`, se você deletar fotos).

## Como a espécie é escolhida

- **Local**: o GPS da foto (vira município pelo mapa do IBGE, no próprio computador); sem GPS,
  o estado e a cidade que você escolhe na tela (botão direito na pasta → "📍 Local").
  As subpastas herdam esse local, menos as que têm um local próprio.
- **Lista de espécies esperadas do estado** (registros públicos do GBIF, que inclui eBird e
  iNaturalist; espécies com 5+ registros). Se o modelo não achar nada nela, usa a lista do
  Brasil; se ainda não achar, mostra "fora do esperado". Se o modelo estiver muito seguro
  (80%+) de uma espécie fora da lista, ela aparece em âmbar (possível raridade).
- **Aprende com você**: numa foto parecida com aves que você já confirmou, a espécie confirmada
  ganha peso (📚). Espécies que o modelo não separa bem (ex.: inhapim × encontro) mostram ⚠.
- Nomes em português: aves, lista do CBRO (as de criação, de gaiola e invasoras que não estão nela,
  lista própria); outros animais, iNaturalist; plantas e fungos, Flora e Funga do Brasil. As outras
  aves de fora do Brasil aparecem só com o nome científico.

## Tags gravadas

Biota > Reino > Classe > Ordem > Família > Gênero > Espécie, cada nível como uma tag:
`Biota|Animalia|Aves|Passeriformes|Turdidae|Turdus|Sabiá-laranjeira (Turdus rufiventris)`.
Os níveis ficam com o nome científico; só a espécie leva o nome popular em português, quando existe.
(Até a 0.9.5 a árvore começava em `Aves|…`: ao abrir a pasta, o programa troca sozinho a das
fotos confirmadas.)
Local no mesmo formato: `Brasil|Minas Gerais|Leandro Ferreira`.

Campos: `digiKam:TagsList`, `MicrosoftPhoto:LastKeywordXMP`, `lr:hierarchicalSubject` e
`dc:subject`. Estrelas em `xmp:Rating`,
`MicrosoftPhoto:Rating` e `acdsee:rating`.

- Ao gravar uma foto, as tags de **ave** que já estavam nela saem (ex.: uma árvore antiga
  `Biota|Animais|Aves|…`), para não duplicar. As outras tags (locais, pessoas, eventos…) ficam.
- Se a foto tiver também o sidecar `foto.CR3.xmp` (criado por alguns programas), fica um só: as tags
  dele (menos as de ave) passam para o `foto.xmp` e ele vai para a Lixeira.
- Gravar só estrelas não mexe nas tags.
- **Pessoas**: o nome confirmado vai como `Pessoas|Nome` e o quadrado do rosto como região
  no padrão MWG (`mwg-rs:RegionInfo`, tipo Face), que outros programas de fotos leem. Regiões de rosto
  de outros programas ficam. Trocar o nome de uma pessoa troca em todas as fotos. Família e grupos
  ficam só no programa. Pessoas antigas da foto (árvore `Pessoas|Grupo|…|Nome` e rostos com nome)
  são trocadas por `Pessoas|Nome` ao gravar. Bicho de estimação: `Pets|Nome`.
- **Metadados** (aba 📝, na borda direita; uma foto ou as selecionadas na grade): autor
  (`dc:creator`), copyright (`dc:rights`), título (`dc:title`), legenda (`dc:description`) e lugar
  (`Iptc4xmpCore:Location`). Autor e copyright padrão ficam em ⚙ Configurações e só entram nas
  fotos que ainda não têm autor, quando a foto é gravada: o autor de outra pessoa nunca é trocado.
- Se a foto já tinha uma espécie nas tags, ela aparece como 1ª opção.
- Se a espécie foi gravada pelo próprio Bem-te-vi (a árvore acima), a foto volta **confirmada** ao
  identificar a pasta de novo, sem regravar nada: por exemplo, depois de formatar o computador sem
  cópia de segurança, ou com fotos vindas de outro computador. Com várias aves na foto, cada espécie
  vai para a ave que a tem entre as sugestões; na dúvida, a foto fica pendente.
- JPG exportado por um programa de fotos (já editado, com as tags dentro do arquivo): a espécie de
  dentro volta **confirmada** e nada é gravado por causa disso (nem o `.xmp` é criado).
- Cópias exportadas (JPG para imprimir, publicar...) numa pasta dentro da pasta das originais, ou ao lado
  dela: ao abrir, cada cópia recebe o que foi **confirmado** na original (mesmo nome e mesma hora):
  espécies, pessoas, objetos, local e estrelas, sem identificar de novo. Se a cópia foi cortada, as marcações
  vão para o lugar certo. Depois, o que você confirmar ou mudar na original passa para a cópia ao abrir a
  pasta dela, menos no que você mudou na própria cópia. As originais não são alteradas e nenhum arquivo é
  criado ao lado das cópias.
- Rótulo próprio para a família (ex.: `Thraupidae (Sanhaços, Tiês, Saíras)`): preencha
  `familias.csv`.

## Testes

`Testes.bat` → opção 1: testes rápidos de segurança (segundos, com arquivos criados na hora):
RAW e JPG intocados, tags e estrelas, caminhos com acento, busca.

## Arquivos

- `confirmar.py` + `confirmar.html`: a tela (servidor local em `127.0.0.1`).
- `identificar.py`: detecção e sugestão de espécies (também roda sozinho no terminal:
  `python identificar.py "C:\pasta" --local "Leandro Ferreira"`).
- `catalogo.py`: pastas salvas e área de dados de cada pasta.
- `taxonomia.py`: nomes, classificação, leitura e gravação do XMP (via ExifTool).
- `localidade.py`: listas por estado (GBIF), municípios e mapa (IBGE), tags de local.
- `metadados.py`: data, hora e GPS das fotos; sequências.
- `memoria.py`: o que o programa aprende com as suas confirmações.
- `revisao.py`: as abas Animais, Plantas, Fungos, Pessoas e Coisas (marcações de todas as pastas).
- `renomear.py`: renomear as fotos de uma pasta.
- `copias.py`: cópias exportadas recebem o cadastro das originais.
- `arrastar.py`: arrastar fotos para fora do programa.
- `descartar.py`: deletar, restaurar, mover (também para outro disco) e colar fotos (com os `.xmp`).
- `copia.py`: cópia de segurança do catálogo (fazer, restaurar, reconectar pastas).
- `atualizar.py`: "Verificar atualização" (procura a versão nova nas Releases deste repositório).
- `bioclip_aves.py`: baixa do BioCLIP 2 só a parte das aves.
- `grupos.py`, `bioclip_grupos.py`, `regioes.py`: os outros grupos de seres vivos, com as listas por estado e os nomes.
- `deteccao.py`: acha as marcações na foto (uma vez por foto, para todos os grupos).
- `rostos.py`: pessoas. `coisas.py`: objetos e cenas. `classificar.py`: estrelas automáticas.
- `previas_externas.py`: mostra a foto editada em outro programa (só leitura).
- `janela.pyw`: a janela própria do programa.
- `sistema.py`: o que muda entre Windows e Linux (Lixeira, copiar arquivos, abrir pastas, discos).
- `preparar.py`: baixa as bibliotecas depois de instalar ("Reparar instalação") e, chamado pelo programa, os modelos.
- `instalador/`: monta o instalador (Windows: `montar.ps1` + `bem-te-vi.iss`, Inno Setup; Linux: `montar_linux.py` + `linux.sh`).
- `ferramentas/`: geram as listas de nomes e espécies que vão com o programa (não são usadas no dia a dia).
- `testes/`: testes rápidos de segurança e teste de acerto.

## Limitações conhecidas

- Windows 10 ou 11 e Linux (64 bits). Mac: talvez no futuro.
- Interface só em português; listas de espécies e locais só do Brasil.
- Outros grupos além das aves: a identificação erra mais do que nas aves; confira antes de confirmar.
- Roda no processador: identificar leva de 2 a 5 segundos por foto, conforme os grupos escolhidos (uma vez por pasta).
- Ainda não grava tags nos vídeos.

## Atualizações previstas

O que está planejado para as próximas versões (sem data definida):

- [x] **Outros grupos além das aves**. Pessoas, objetos e cenas também.
- [x] **Avaliação automática das imagens**: estrelas pela qualidade da foto.
- [ ] **Tags nos vídeos**: espécie, local e estrelas também nos vídeos.

Sugestões são bem-vindas (veja Contato). Encontrou um problema? Abra uma *issue* aqui no
GitHub ou mande um e-mail.

## Contato

Sugestões e dúvidas: **bemtevireconhece@gmail.com**

## Autor, licença e créditos

Criado e mantido por **João Carlos Lopes Ferreira** ([@joaocarloslf](https://www.instagram.com/joaocarloslf/) no Instagram). © 2026 João Carlos Lopes Ferreira.
Colaboradores em `AUTORES.md`.

Bem-te-vi é software livre, sob a licença **GNU AGPL-3.0** (veja `LICENSE`), a mesma do
Ultralytics YOLO, que ele usa. A lista completa de programas, modelos e dados, com as
licenças de cada um, está em `CREDITOS.md`.

- [BioCLIP 2](https://imageomics.github.io/bioclip-2/) (Imageomics): MIT.
- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics): AGPL-3.0.
- [ExifTool](https://exiftool.org/) (Phil Harvey).
- Dados: [GBIF](https://www.gbif.org/) (ocorrências), [CBRO](http://www.cbro.org.br/)
  (nomes e classificação das aves do Brasil), [iNaturalist](https://www.inaturalist.org/) (nomes),
  [Jardim Botânico do Rio de Janeiro](https://www.gov.br/jbrj/) (Flora e Funga, Catálogo da Fauna), [IBGE](https://www.ibge.gov.br/) (municípios e malha).

<sub>**Isenção de responsabilidade.** O Bem-te-vi é oferecido "como está", sem garantia de nenhum tipo.
O uso é por conta e risco de quem usa: o autor e os colaboradores não se responsabilizam pelo uso que se
faz do programa nem por perdas de fotos, arquivos ou dados, nem por quaisquer outros danos, diretos ou
indiretos, decorrentes do uso ou da impossibilidade de usar o programa. Mantenha cópias de segurança das
suas fotos. Veja também as seções 15 e 16 da licença (`LICENSE`).</sub>
