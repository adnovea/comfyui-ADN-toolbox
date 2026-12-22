# Metadata Helper (ADN)

**ID du Node :** `ADN_Image_Metadata_Helper_Node`  
**Catégorie :** `ADN/Image data`

## Présentation

Un node utilitaire simplifié permettant de créer ou d'enrichir une chaîne de métadonnées JSON avec horodatage ISO automatique, génération d'imagette JPEG en Data URI à partir d'une entrée image, et jusqu'à 5 paires clé-valeur personnalisées dynamiques. Connectez sa sortie directement à **Image Saver (ADN)** ou **Audio Saver (ADN)**.

## Entrées

### Requises

| Paramètre                          | Type      | Description                                                                                                                                                                                                                        |
|:---------------------------------- |:--------- |:---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `current_date`                     | `BOOLEAN` | Lorsqu'il est actif (`Current date`), injecte automatiquement la date et l'heure système courantes dans la clé `date` au format ISO-8601 (`YYYY-MM-DDTHH:MM:SS`), en écrasant toute entrée `date` existante dans le JSON d'entrée. |
| `extra_key_1` .. `extra_key_5`     | `STRING`  | Noms des clés JSON personnalisées affichés dynamiquement via le bouton **Add metadata** (jusqu'à 5 paires).                                                                                                                        |
| `extra_value_1` .. `extra_value_5` | `STRING`  | Valeurs texte associées aux clés `extra_key_N` correspondantes. Les paires dont la clé ou la valeur est vide sont ignorées.                                                                                                        |

### Optionnelles

| Paramètre       | Type     | Description                                                                                                                                                                                                                                             |
|:--------------- |:-------- |:------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `metadata_json` | `STRING` | Chaîne de métadonnées JSON existante (ex. provenant de **Image Loader (ADN)**, **Audio Loader (ADN)** ou **Metadata Builder (ADN)**) dont les entrées sont conservées sauf en cas d'écrasement.                                                         |
| `image`         | `IMAGE`  | Entrée image optionnelle automatiquement redimensionnée proportionnellement à **500x500px** maximum, encodée en **JPEG** au format Data URI (`data:image/jpeg;base64,...`), et enregistrée sous la clé `thumbnail` (écrasant toute imagette existante). |

## Sorties

| Sortie          | Type     | Description                                                                                                                                    |
|:--------------- |:-------- |:---------------------------------------------------------------------------------------------------------------------------------------------- |
| `metadata_json` | `STRING` | La chaîne JSON mise à jour contenant les paires clé-valeur fusionnées, la clé `date` automatique et la Data URI `thumbnail` (ou `""` si vide). |

## Contrôles UI & Comportement

* **Paires dynamiques (`Add metadata` / `✕ Remove`) :** Cliquez sur **Add metadata** en bas du node pour afficher jusqu'à 5 paires clé-valeur personnalisées. Cliquez sur **✕ Remove** à côté d'une paire pour effacer ses champs et remonter les lignes suivantes.
* **Écrasement & Transmission :** Toutes les entrées provenant de `metadata_json` en entrée sont recopiées en sortie. Tout champ automatique actif (`current_date`, `image`) ou toute paire personnalisée non vide écrase les clés identiques du JSON d'entrée.
* **Compatibilité multi-médias :** Génère des métadonnées JSON standardisées compatibles aussi bien avec **Image Saver (ADN)** (EXIF/XMP/PNG) qu'avec **Audio Saver (ADN)** (tags et pochettes ID3v2/Vorbis pour WAV, FLAC, OGG et MP3).
