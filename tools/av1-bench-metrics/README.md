# av1-bench-metrics

Mesures SSIMULACRA 2 sur des vidéos décodées par les exécutables système FFmpeg et ffprobe. Le crate utilise `fast-ssim2 0.10.0` sans sa feature Rayon. Rayon répartit les images ou les candidats indépendants entre les threads. Le binaire ouvre les décodeurs en lecture seule et écrit un seul objet JSON sur stdout. Un décodage incomplet, une différence de dimensions ou de nombre d’images entraîne une sortie en erreur.

## Compilation

Depuis la racine du dépôt avec un environnement Rust stable récent et FFmpeg incluant le filtre `zscale` :

```bash
cargo test --locked --manifest-path av1-bench-metrics/Cargo.toml
cargo clippy --locked --manifest-path av1-bench-metrics/Cargo.toml -- -D warnings
cargo install --locked --path av1-bench-metrics --root "$HOME/.local"
```

Dans un Dockerfile dont le contexte de build est la racine du dépôt, insérer ce stage avant le stage final :

```dockerfile
FROM rust:bookworm AS builder
WORKDIR /build/av1-bench-metrics
COPY av1-bench-metrics/Cargo.toml av1-bench-metrics/Cargo.lock ./
COPY av1-bench-metrics/src/ ./src/
RUN cargo install --locked --path . --root /usr/local
```

Dans le stage final, basé sur une distribution glibc compatible avec Debian Bookworm et contenant FFmpeg et ffprobe :

```dockerfile
COPY --from=builder /usr/local/bin/av1-bench-metrics /usr/local/bin/av1-bench-metrics
```

## Commandes

```bash
av1-bench-metrics compare --ref ref.mkv --dist av1.mkv --step 4 --threads 2 --worst-crop 960x540
av1-bench-metrics batch --ref ref.mkv --dist B0=baseline.mkv --dist hdr=hdr.mkv --step 4 --threads 2
av1-bench-metrics profile --input ref.mkv --step 24
```

`compare` retourne la moyenne, les percentiles interpolés p05/p01, le minimum et les cinq pires images parmi les images échantillonnées. Les indices d’image commencent à zéro. Avec `--worst-crop`, la région indiquée maximise la somme de la carte spatiale d’erreur sur l’image au score le plus bas. Les dimensions du crop sont bornées par celles de l’image.

`batch` retourne les mêmes statistiques dans `results[id]`. Il construit une référence perceptuelle par image échantillonnée et décode chaque flux une fois. Le nombre de décodeurs augmente avec le nombre de candidats. La mémoire des buffers vidéo est indépendante de la durée du film. Le calcul exact des percentiles conserve un score scalaire par image échantillonnée et candidat.

Les flux sont convertis en RGB 16 bits pleine plage. La conversion utilise les métadonnées de couleur, un transfert sRGB en SDR et les descripteurs BT.2100 en PQ ou HLG (1000 nits). Si les métadonnées couleur manquent, le décodeur suppose BT.709 en SDR, avec une matrice SMPTE170M pour la vidéo YUV de hauteur au plus 576. Les choix de conversion de couleur, de rééchantillonnage chromatique et d’agrégation peuvent influencer la comparaison entre implémentations.

`profile` mesure la proportion de blocs 8×8 dont la luma RGB normalisée (coefficients 0,2126 / 0,7152 / 0,0722) a un écart-type inférieur ou égal à 0,035. Dans ces blocs, il mesure la moyenne des carrés du Laplacien à quatre voisins à l’intérieur du bloc. Un clip sans échantillon de Laplacien exploitable reçoit une énergie de zéro.
