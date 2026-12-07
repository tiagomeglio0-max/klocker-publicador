# Publicador automático de Klocker Eventos

Publica solo en Instagram lo que está en `cola.csv`, usando la API oficial de Meta.

- `cola.csv`: qué se publica, cuándo y con qué texto. Estados: `pendiente`, `publicado`, `error`, `pausado`, `manual`.
- `media/`: imágenes y videos (se sirven públicos por GitHub Pages para que Instagram los descargue).
- `publicar.py`: el motor. Corre cada 20 minutos con GitHub Actions (`.github/workflows/publicar.yml`).

Para pausar una pieza: cambiá su estado a `pausado`. Para reactivarla: `pendiente`.
Para frenar todo: Actions → "Publicar en Instagram" → Disable workflow.
