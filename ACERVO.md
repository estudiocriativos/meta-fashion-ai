# Acervo: do "gerei mil imagens" ao "carrossel pronto"

O Acervo pega tudo o que a Fran gera no **Midjourney, ChatGPT e Gemini** e faz quatro coisas:

1. **Importa e organiza.** Desempacota os zips, identifica de qual IA veio cada arquivo, recupera o prompt quando dá, tira duplicados (inclusive a mesma imagem salva duas vezes em tamanhos diferentes) e guarda tudo em `biblioteca/AAAA-MM/origem/`.
2. **Analisa cada imagem ou vídeo com IA (Claude).** Gera descrição, categoria, estética, peças, nota de qualidade de 1 a 10, defeitos típicos de IA (mãos, rosto, texto) e se a peça serve de capa.
3. **Sugere carrosséis**, com capa, ordem dos slides, conceito, legenda no tom de voz dela e hashtags. Vídeos viram sugestão de Reels.
4. **Exporta o carrossel pronto para postar.** Os slides saem em 1080×1350 (4:5), 1:1 ou 9:16, junto com `legenda.txt` e `roteiro.txt`, tudo num `.zip`.

## Como rodar

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # opcional; sem a chave, funciona no modo sem IA
streamlit run app.py           # menu lateral → "▣ Acervo"
```

Os dados ficam em `./dados_acervo/`. Para mudar o lugar (por exemplo, uma pasta do Google Drive), use `ACERVO_DIR=/caminho`.

## Como os arquivos chegam

Nenhuma das três plataformas tem uma API oficial que deixe baixar o histórico de gerações automaticamente, e automatizar o login delas pelo navegador viola os termos de uso (o Midjourney bane contas por isso). Por isso o sistema trabalha com o que cada plataforma permite baixar:

| Plataforma | Como baixar em lote | O que o Acervo recupera |
|---|---|---|
| **Midjourney** | Site → Organize/Archive → selecionar várias → Download (.zip) | prompt (vem no nome do arquivo e nos metadados) |
| **ChatGPT** | Configurações → Controles de dados → **Exportar dados** (chega um .zip por e-mail) | prompt e data de cada imagem (lidos do `conversations.json`) |
| **Gemini** | Botão de download em cada imagem/vídeo, ou **Google Takeout** | origem pelo nome `Gemini_Generated_Image_…` e pelos metadados |

Há três formas de entregar os arquivos:

- **Upload no app**: arrastar os arquivos ou o .zip na aba *Importar*.
- **Pasta de entrada**: jogar os arquivos em `dados_acervo/entrada/` (ou nas subpastas `midjourney/`, `chatgpt/`, `gemini/`) e clicar em *Importar pasta agora*.
- **Automático**: deixar rodando no computador da Fran. Tudo que ela baixar de IA na pasta Downloads entra sozinho, e o resto da pasta fica onde está:

  ```bash
  python -m acervo vigiar --pasta ~/Downloads --so-ia
  ```

## Linha de comando

```bash
python -m acervo tudo                  # importar + analisar + sugerir
python -m acervo importar --pasta ~/Downloads/mj --copiar
python -m acervo analisar
python -m acervo sugerir --quantidade 8
python -m acervo status
python -m acervo exportar 3 --formato 4:5 --encaixar
```

## IA usada

As análises e sugestões usam o modelo `claude-opus-5-5` com saída em JSON validado por schema. Para trocar o modelo, use a variável `ACERVO_MODELO`. O fallback de recusa do servidor (`fallbacks: "default"`) fica ativado.

- A análise por imagem usa esforço `low`, roda 4 em paralelo e envia uma miniatura de 1024px. Para vídeos, envia 3 frames.
- A sugestão de carrosséis manda só o catálogo em texto, em lotes de até 220 itens, com esforço `high`.

Sem chave da API, tudo continua funcionando no modo sem IA: os itens são agrupados por paleta de cor e mês, com uma legenda genérica.

## Testes

```bash
python -m pytest -q tests
```
