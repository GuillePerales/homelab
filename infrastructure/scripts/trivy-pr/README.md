# trivy-pr

En cada PR que cambia un compose, escanea con Trivy la imagen de antes y la de después y comenta qué CVE altas y
críticas con arreglo entran y salen (workflow `.github/workflows/trivy.yml`). Junto a Renovate dice si una
actualización mejora o empeora. No bloquea la fusión: el check solo falla si una imagen no se puede escanear.

En local, con Docker: `python3 infrastructure/scripts/trivy-pr/trivy-pr.py <commit base> [commit]`.

No escanea las imágenes con el tag en una variable. El escaneo de lo que ya está en marcha sigue siendo del rol
`trivy_scan`.
