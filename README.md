# WallShift Studio

Repo local sugerido: `wallshift-studio`.

Ferramenta local para baixar wallpapers por URL e gerar versoes ajustadas para os seus monitores.

> Nota: links diretos de imagem funcionam melhor. Links publicos do Pinterest sao tratados tentando ler metatags como `og:image`; paginas privadas, bloqueadas ou que exigem login podem nao funcionar.

## Recursos

- Baixa imagens de URLs diretas ou paginas publicas com imagem de preview.
- Converte para perfis de monitor configuraveis.
- Mostra no terminal a resolucao original e a resolucao gerada.
- Usa Real-ESRGAN para upscale de verdade em arte/anime quando instalado.
- Aplica realce leve para arte/desenho depois do resize.
- Suporta modos de ajuste:
  - `cover`: preenche a tela cortando as sobras.
  - `contain`: mantem a imagem inteira com fundo desfocado.
  - `stretch`: estica para a resolucao alvo.
- Gera JPEG ou PNG.

## Instalacao

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Se o PowerShell bloquear `Activate.ps1`, voce pode liberar so para a janela atual:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Ou rodar sem ativar o ambiente:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m printerest process "https://exemplo.com/wallpaper.jpg"
```

## AI upscale

Instale o Real-ESRGAN portatil:

```powershell
.\.venv\Scripts\python.exe -m printerest install-upscaler
```

Depois rode normalmente:

```powershell
.\.venv\Scripts\python.exe -m printerest process "https://exemplo.com/wallpaper.jpg"
```

Quando o AI upscale estiver ativo, a saida mostra algo assim:

```text
Created output\wallpaper-monitor-4k-3840x2160.jpg (736x1104 -> AI 2944x4416 -> 3840x2160)
```

O arquivo intermediario com upscale fica em `output/upscaled/`, caso voce queira comparar.

## Comeco rapido

Voce ja pode editar `monitors.json`, que vem com exemplos de 4K e QHD. Se quiser recriar a configuracao inicial:

```powershell
python -m printerest init-config
```

Depois baixe uma imagem:

```powershell
python -m printerest download "https://exemplo.com/wallpaper.jpg"
```

Baixe e converta em uma unica etapa. Troque a URL de exemplo por um link real de imagem ou pin publico:

```powershell
python -m printerest process "https://exemplo.com/wallpaper.jpg"
```

Converta uma imagem para todos os monitores:

```powershell
python -m printerest convert ".\downloads\wallpaper.jpg"
```

Ou processe uma pasta inteira:

```powershell
python -m printerest batch ".\downloads"
```

## Exemplo de `monitors.json`

```json
{
  "profiles": [
    {
      "name": "monitor-4k",
      "width": 3840,
      "height": 2160,
      "fit": "cover"
    },
    {
      "name": "ultrawide",
      "width": 3440,
      "height": 1440,
      "fit": "cover"
    }
  ],
  "output_format": "jpg",
  "quality": 95,
  "enhance": "art",
  "upscaler": "realesrgan",
  "upscaler_model": "realesrgan-x4plus-anime",
  "upscaler_scale": 4,
  "upscaler_exe": "tools/realesrgan/realesrgan-ncnn-vulkan.exe"
}
```

Use `fit: "contain"` para imagens verticais do Pinterest, porque ele preserva a arte inteira. Use `fit: "cover"` apenas quando voce aceitar cortes para preencher 100% da tela.

Para desligar o AI upscale, mude `"upscaler": "none"` em `monitors.json`.

## Interface React

Instale as dependencias uma vez:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm.cmd install
cd ..
```

Gere o build da interface:

```powershell
cd frontend
npm.cmd run build
cd ..
```

Abra a interface com:

```powershell
.\start-web.bat
```

Ou rode manualmente em dois terminais:

```powershell
.\.venv\Scripts\python.exe -m uvicorn printerest.api:app --host 127.0.0.1 --port 8765
```

```powershell
cd frontend
npm.cmd run dev -- --port 5173
```

A interface fica em `http://127.0.0.1:8765`.

Depois de enviar ou baixar uma imagem, use os botoes de rotacao para corrigir imagens que vieram em retrato por engano antes de gerar/aplicar o wallpaper. A rotacao e aplicada antes do Real-ESRGAN e antes da adaptacao por monitor.

Use o botao `Downloads` para salvar o wallpaper final combinado na pasta `Downloads` do Windows.

Use `Pasta/lote` para selecionar varias imagens ou uma pasta de imagens. O botao `Salvar lote` gera upscale/adaptacao para todos os monitores selecionados e salva as variacoes em `Downloads\WallShift Studio\...`.

O modelo padrao de upscale e `realesr-animevideov3`, usando tile fixo para evitar saidas em mosaico em algumas GPUs.

Cole uma URL de board/pasta publica do Pinterest e use `Board Pinterest` para baixar as imagens visiveis. O export salva em `Downloads\WallShift Studio\nome-do-board\Monitor 1\contain`, `cover`, `stretch`, repetindo para cada monitor detectado.
