"""What the description of a release says, in each language that it can be written in. What is measured goes in the {}."""
import re
from types import SimpleNamespace


def spanish(items):
    return (" e " if items and re.match(r"h?i(?!e)", items[-1]) else " y ").join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def with_word(word):
    return lambda items: word.join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


ES = SimpleNamespace(
    final="descripcion_es.txt", draft="descripcion_es.borrador.txt", point=",", thousands=".", join=spanish, the=lambda name: f"el {name}",
    title_gap="títol en castellà",
    langs=dict(cat="catalán", spa="castellano", eng="inglés", jpn="japonés", fra="francés", ita="italiano", deu="alemán", por="portugués",
               kor="coreano", zho="chino", rus="ruso", eus="euskera", glg="gallego", nld="neerlandés", swe="sueco", dan="danés", nor="noruego",
               nob="noruego", fin="finés", pol="polaco", ces="checo", hun="húngaro", ron="rumano", ell="griego", tur="turco", ara="árabe",
               heb="hebreo", hin="hindi", tha="tailandés", vie="vietnamita", ukr="ucraniano"),
    roles=dict(exigent="exigente", fosca="oscura", representativa="típica", detall="detalle", moviment="movimiento"),
    filters="Filtros", frames="Fotogramas", audio="Audio", subtitles="Subtítulos", chapters="Capítulos", retouch="Retoque",
    source="Fuente", notes="Notas del encode", quality="Calidad", against="Calidad — VMAF frente a la fuente ({})",
    forced="forzados", deaf="para sordos", full="completos",
    core="{} reducido a su núcleo DTS", ddp="{} convertido a DD+", untouched="{}, tal cual",
    lossless=("{} pasado a {} sin pérdida (el MD5 del audio decodificado coincide con el de la fuente)",
              "{} pasados a {} sin pérdida (el MD5 del audio decodificado coincide con el de la fuente en cada pista)"),
    fixed=("1 línea corregida", "{} líneas corregidas"),
    nothing="ninguno", left_out=(" No se incluye: {}.", " No se incluyen: {}."), all_kept=" No se ha quitado ninguna pista.",
    no_crop="Sin recorte.", whole="Sin recorte (la imagen ocupa los {}).", cropped="Recorte de las franjas negras: imagen de {}.",
    same="los mismos que la fuente ({}), con la alineación comprobada en varios puntos.",
    same_all="los mismos que la fuente en cada episodio, con la alineación comprobada en todos.",
    same_some="los mismos que la fuente en {} episodios, con la alineación comprobada en cada uno.",
    dv_kept="conservado, y comprobado contra los cambios de plano.", dv_lost="no se conserva.",
    no_chapters="no hay.", chapters_kept="{}, los de la fuente.", silent="nada que decir.",
    sample="Muestra", calibration="Pruebas de calibración ({}muestras de 60 s, VMAF media armónica)", of_episode="episodio {}, ", chosen="Elegido CRF {}",
    why_all=": el más alto de los medidos en el que todas las muestras llegan a {}.",
    why_light=": el más alto de los medidos en el que llegan a {} todas las muestras menos la oscura. ",
    scores="Media armónica: {}   |   Peor 1%: {}   |   Mínimo: {}", mean=" (media {})",
    hdr4k="Es 4K HDR: el VMAF no se mide sobre la película entera. ", looked="La calidad se ha comprobado comparando imágenes ampliadas del encode con las de la fuente.",
    again=("una escena codificada de nuevo a CRF {crf}; el resto es el primer encode.", "{n} escenas codificadas de nuevo a CRF {crf}; el resto es el primer encode."),
    measured="Medido sobre la película entera, no sobre muestras.", blocks=" Por bloques de 30 minutos: {}.", measured_each="Medido sobre cada episodio entero, no sobre muestras.",
    ssimu2="SSIMULACRA2: media {}, peor 5% {}.", average="{} de media", film="película completa", episode="episodio completo", episodes="{} episodios",
    comparison="Comparación", toned="Imágenes HDR convertidas a SDR, las dos igual, para verlas en cualquier pantalla.",
    columns=("Media arm.", "Peor 1%", "Mínimo"), by_episode="VMAF por episodio")

CA = SimpleNamespace(
    final="descripcio_ca.txt", draft="descripcio_ca.esborrany.txt", point=",", thousands=".", join=with_word(" i "),
    the=lambda name: ("l’" if re.match("[aeiouhàèéíòóú]", name) else "el ") + name,
    title_gap="títol en català",
    langs=dict(cat="català", spa="castellà", eng="anglès", jpn="japonès", fra="francès", ita="italià", deu="alemany", por="portuguès",
               kor="coreà", zho="xinès", rus="rus", eus="basc", glg="gallec", nld="neerlandès", swe="suec", dan="danès", nor="noruec",
               nob="noruec", fin="finès", pol="polonès", ces="txec", hun="hongarès", ron="romanès", ell="grec", tur="turc", ara="àrab",
               heb="hebreu", hin="hindi", tha="tailandès", vie="vietnamita", ukr="ucraïnès"),
    roles=dict(exigent="exigent", fosca="fosca", representativa="típica", detall="detall", moviment="moviment"),
    filters="Filtres", frames="Fotogrames", audio="Àudio", subtitles="Subtítols", chapters="Capítols", retouch="Retoc",
    source="Font", notes="Notes de l’encode", quality="Qualitat", against="Qualitat — VMAF respecte de la font ({})",
    forced="forçats", deaf="per a sords", full="complets",
    core="{} reduït al seu nucli DTS", ddp="{} convertit a DD+", untouched="{}, sense tocar",
    lossless=("{} passat a {} sense pèrdua (l’MD5 de l’àudio descodificat coincideix amb el de la font)",
              "{} passats a {} sense pèrdua (l’MD5 de l’àudio descodificat coincideix amb el de la font a cada pista)"),
    fixed=("1 línia corregida", "{} línies corregides"),
    nothing="cap", left_out=(" No s’hi inclou: {}.", " No s’hi inclouen: {}."), all_kept=" No s’ha tret cap pista.",
    no_crop="Sense retallar.", whole="Sense retallar (la imatge ocupa els {}).", cropped="Franges negres retallades: imatge de {}.",
    same="els mateixos que la font ({}), amb l’alineació comprovada en diversos punts.",
    same_all="els mateixos que la font a cada episodi, amb l’alineació comprovada en tots.",
    same_some="els mateixos que la font en {} episodis, amb l’alineació comprovada en cadascun.",
    dv_kept="conservat, i comprovat amb els canvis de pla.", dv_lost="no es conserva.",
    no_chapters="no n’hi ha.", chapters_kept="{}, els de la font.", silent="res a dir.",
    sample="Mostra", calibration="Proves de calibratge ({}mostres de 60 s, VMAF mitjana harmònica)", of_episode="episodi {}, ", chosen="Triat el CRF {}",
    why_all=": el més alt dels mesurats en què totes les mostres arriben a {}.",
    why_light=": el més alt dels mesurats en què arriben a {} totes les mostres menys la fosca. ",
    scores="Mitjana harmònica: {}   |   Pitjor 1%: {}   |   Mínim: {}", mean=" (mitjana {})",
    hdr4k="És 4K HDR: el VMAF no es mesura sobre la pel·lícula sencera. ", looked="La qualitat s’ha comprovat comparant imatges ampliades de l’encode amb les de la font.",
    again=("una escena codificada de nou amb CRF {crf}; la resta és el primer encode.", "{n} escenes codificades de nou amb CRF {crf}; la resta és el primer encode."),
    measured="Mesurat sobre la pel·lícula sencera, no sobre mostres.", blocks=" Per blocs de 30 minuts: {}.", measured_each="Mesurat sobre cada episodi sencer, no sobre mostres.",
    ssimu2="SSIMULACRA2: mitjana {}, pitjor 5% {}.", average="{} de mitjana", film="pel·lícula completa", episode="episodi complet", episodes="{} episodis",
    comparison="Comparació", toned="Imatges HDR convertides a SDR, totes dues igual, per veure-les en qualsevol pantalla.",
    columns=("Mitj. harm.", "Pitjor 1%", "Mínim"), by_episode="VMAF per episodi")

EN = SimpleNamespace(
    final="description_en.txt", draft="description_en.draft.txt", point=".", thousands=",", join=with_word(" and "), the=lambda name: f"the {name}",
    title_gap="títol en anglès",
    langs=dict(cat="Catalan", spa="Spanish", eng="English", jpn="Japanese", fra="French", ita="Italian", deu="German", por="Portuguese",
               kor="Korean", zho="Chinese", rus="Russian", eus="Basque", glg="Galician", nld="Dutch", swe="Swedish", dan="Danish", nor="Norwegian",
               nob="Norwegian", fin="Finnish", pol="Polish", ces="Czech", hun="Hungarian", ron="Romanian", ell="Greek", tur="Turkish", ara="Arabic",
               heb="Hebrew", hin="Hindi", tha="Thai", vie="Vietnamese", ukr="Ukrainian"),
    roles=dict(exigent="demanding", fosca="dark", representativa="typical", detall="detail", moviment="motion"),
    filters="Filters", frames="Frames", audio="Audio", subtitles="Subtitles", chapters="Chapters", retouch="Retouch",
    source="Source", notes="Encode notes", quality="Quality", against="Quality — VMAF against the source ({})",
    forced="forced", deaf="SDH", full="full",
    core="{} reduced to its DTS core", ddp="{} converted to DD+", untouched="{}, untouched",
    lossless=("{} converted to {} without loss (the MD5 of the decoded audio matches the source)",
              "{} converted to {} without loss (the MD5 of the decoded audio matches the source in every track)"),
    fixed=("1 line corrected", "{} lines corrected"),
    nothing="none", left_out=(" Not included: {}.",) * 2, all_kept=" No track was removed.",
    no_crop="No crop.", whole="No crop (the picture fills the {}).", cropped="Black bars cropped: the picture is {}.",
    same="the same as the source ({}), with the alignment checked at several points.",
    same_all="the same as the source in every episode, with the alignment checked in all of them.",
    same_some="the same as the source in {} episodes, with the alignment checked in each one.",
    dv_kept="kept, and checked against the shot changes.", dv_lost="not kept.",
    no_chapters="none.", chapters_kept="{}, as in the source.", silent="nothing to add.",
    sample="Sample", calibration="Calibration tests ({}60 s samples, VMAF harmonic mean)", of_episode="episode {}, ", chosen="Chosen CRF {}",
    why_all=": the highest one measured at which every sample reaches {}.",
    why_light=": the highest one measured at which every sample but the dark one reaches {}. ",
    scores="Harmonic mean: {}   |   Worst 1%: {}   |   Minimum: {}", mean=" (mean {})",
    hdr4k="It is 4K HDR: VMAF is not measured on the whole film. ", looked="The quality was checked by comparing enlarged pictures of the encode with those of the source.",
    again=("one scene encoded again at CRF {crf}; the rest is the first encode.", "{n} scenes encoded again at CRF {crf}; the rest is the first encode."),
    measured="Measured on the whole film, not on samples.", blocks=" In blocks of 30 minutes: {}.", measured_each="Measured on each whole episode, not on samples.",
    ssimu2="SSIMULACRA2: mean {}, worst 5% {}.", average="{} on average", film="whole film", episode="whole episode", episodes="{} episodes",
    comparison="Comparison", toned="HDR pictures converted to SDR, both in the same way, to be seen on any screen.",
    columns=("Harm. mean", "Worst 1%", "Minimum"), by_episode="VMAF by episode")

WORDS = dict(es=ES, ca=CA, en=EN)
