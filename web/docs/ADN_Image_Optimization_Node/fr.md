# Calculateur de Correction d'Image (ADN)

**ID du Nœud :** `ADN_Image_Optimization_Node`  
**Catégorie :** `ADN/Image color`

## Aperçu

Le **Calculateur de Correction d'Image (ADN)** (`ADN_Image_Optimization_Node`) fusionne des statistiques objectives de pixels (provenant de `ADN_Image_Analysis_Node`) avec des diagnostics sémantiques de scène issus d'un modèle vision-langage (VLM, tel qu'Ollama ou Llama.cpp) afin de calculer des paramètres bornés de restauration d'image, formatés en JSON pour **Image Processing (ADN)** (`ADN_Image_Processing_Node`).

---

## Entrées et Sorties

| Direction              | Nom du Port       | Type     | Description                                                                                                                                           |
|:---------------------- |:----------------- |:-------- |:----------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Entrée Requise**     | `metrics_in`      | `STRING` | Chaîne JSON contenant les métriques radiométriques brutes (`mean_luma`, `std_luma`, `p01`, `p99`, moyennes RVB, `lap_std`, `mean_sat`).               |
| **Entrée Optionnelle** | `ollama_result`   | `STRING` | Diagnostic JSON renvoyé par un VLM décrivant le type de scène, l'exposition, le contraste, la dominante de couleur, le voile, le grain et la netteté. |
| **Sortie**             | `corrections_out` | `STRING` | Charge utile JSON formatée contenant les 13 paramètres de correction bornés prêts pour `ADN_ImageProcessing`.                                         |

---

## Paramètres de Sortie Calculés (`corrections_out`)

### Tonalité et Exposition

* **`brightness`** (`-0.50` à `+0.50`, défaut `0.00`) : Décale la luminance globale vers la cible de la scène (`0.22` pour les scènes de nuit, `0.62` pour la neige lumineuse, `0.48` pour la lumière du jour standard).
* **`contrast`** (`0.50` à `2.00`, défaut `1.00`) : Étend ou compresse le contraste des tons moyens en fonction de l'écart-type de luminance mesuré (`std_luma`) et de l'évaluation du contraste par le VLM.
* **`gamma`** (`0.20` à `3.00`, défaut `1.00`) : Ajuste la courbe de puissance des tons moyens (`> 1.0` rehausse les ombres/tons moyens ; `< 1.0` assombrit les tons moyens).

### Balance des Couleurs sur 6 Axes

* **`cyan_red_balance`** (`-0.80` à `+1.50`, défaut `0.00`) : Neutralise les dominantes rouge ou cyan (`-` ajoute du Cyan, `+` ajoute du Rouge).
* **`magenta_green_balance`** (`-0.80` à `+1.50`, défaut `0.00`) : Neutralise les dominantes vert ou magenta (`-` ajoute du Magenta, `+` ajoute du Vert).
* **`yellow_blue_balance`** (`-0.80` à `+1.50`, défaut `0.00`) : Neutralise les dominantes bleu ou jaune (`-` ajoute du Jaune/chaleur, `+` ajoute du Bleu/froideur).
* *Protections sémantiques :* Préserve automatiquement les tons bleu/cyan naturels lorsque `sky_or_water_dominant` vaut `true`, et atténue les décalages vert/bleu lorsque `has_skin_tones` vaut `true`.

### Bruit, Netteté et Contraste Local

* **`noise_reduction`** (`0` à `10`, défaut `0`) : Combine l'évaluation du grain par le VLM (`70%`) avec la variance laplacienne des contours (`30%`) pour définir l'intensité de la réduction du bruit de chrominance/luminance.
* **`edge_sharpening`** (`0.00` à `2.50`, défaut `0.00`) : Définit l'acutance du masque flou (unsharp-mask), automatiquement réduite lorsqu'une forte réduction du bruit est appliquée (`>= 6`) ou que des tons chair humains sont détectés.
* **`local_contrast_clahe`** (`0.00` à `5.00`, défaut `0.00`) : Définit l'amélioration adaptative du contraste local (CLAHE), adoucie de `30%` sur les portraits/tons chair.

### Niveaux et Saturation

* **`black_level_offset`** (`-0.30` à `+0.30`, défaut `0.00`) : Décale le plancher des noirs (`+` supprime le voile atmosphérique/pellicule basé sur `p01` ; `-` approfondit les ombres sur les images sous-exposées).
* **`black_threshold_pct`** (`0.00` à `10.00`, défaut `1.00`) : Seuil d'écrêtage du percentile inférieur (`0.2%` pour les scènes de nuit, `1.5%` pour un voile épais, `1.0%` standard).
* **`white_threshold_pct`** (`90.00` à `100.00`, défaut `99.00`) : Seuil d'écrêtage du percentile supérieur (`99.8%` pour la neige, `98.5%` pour les tirages très délavés, `99.0%` standard).
* **`global_saturation`** (`0.00` à `2.00`, défaut `1.00`) : Met à l'échelle la saturation des couleurs CIE LAB vers une cible équilibrée (`0.32`–`0.36`), plafonnée à `1.18` lorsque des tons chair sont présents.

<br>

## Configuration du Modèle Vision-Langage (VLM)

Veuillez vous référer au fichier d'exemple `workflow/ADN_Batch_Image_Processing.json`. Le VLM est configuré pour analyser l'image et produire un résultat structuré compatible avec le nœud actuel. De plus, des mots-clés prédéfinis ajusteront automatiquement les paramètres de correction d'image :

| Propriétés              | Valeurs                                                                                                  |
|:----------------------- |:-------------------------------------------------------------------------------------------------------- |
| `visual_subject`        | `Texte libre`<br/>peut être extrait à l'aide d'un nœud Regex avec : <br/>`(?<="visual_subject": ")[^"]*` |
| `environment`           | `outdoor`, `indoor`                                                                                      |
| `scene_type`            | `daylight`, `overcast_outdoor`, `indoor`, `night`, `sunset_sunrise`, `snow_bright`, `portrait`           |
| `has_skin_tones`        | `true`, `false`                                                                                          |
| `sky_or_water_dominant` | `true`, `false`                                                                                          |
| `exposure`              | `severely_underexposed`, `underexposed`, `normal`, `overexposed`, `severely_overexposed`                 |
| `contrast`              | `very_flat_faded`, `low`, `normal`, `high`                                                               |
| `color_cast`            | `none`, `magenta`, `red`, `yellow`, `green`, `cyan`, `blue`                                              |
| `cast_severity`         | `none`, `mild`, `moderate`, `severe`                                                                     |
| `haze_veil`             | `none`, `light`, `heavy`                                                                                 |
| `grain_noise`           | `low`, `medium`, `high`                                                                                  |
| `sharpness`             | `soft_blurry`, `normal`, `sharp`                                                                         |
