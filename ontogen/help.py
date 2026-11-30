"""Aide pour l'expert métier : à quoi sert chaque étape, quoi décider, et ce que chaque décision change.

Mots simples, sans jargon d'ontologie sauf s'il est expliqué. Servie telle quelle par l'API (`GET /help`),
pour que la page Angular et le prototype Streamlit affichent le même texte.
"""
from __future__ import annotations

GLOSSARY: dict[str, str] = {
    "Ontologie de domaine": (
        "Le vocabulaire et la structure d'un métier (par exemple les fonds d'investissement), définis une fois et "
        "utilisés par toutes les bases de connaissances de ce métier. Elle dit quelles sortes de choses existent, ce "
        "qu'on peut en dire et comment elles sont reliées. L'ingestion s'en sert pour reconnaître les faits dans les "
        "documents ; la recherche s'en sert pour répondre aux questions. Elle décrit des sortes de choses, jamais les "
        "choses particulières elles-mêmes."),
    "Classe": (
        "Une sorte de chose du domaine : Fonds, Entreprise, Investissement. Chaque chose particulière trouvée dans un "
        "document (tel fonds, telle entreprise) devient un nœud du graphe avec une classe. Une bonne classe désigne des "
        "choses qui restent ce qu'elles sont et ont leurs propres faits. Ce n'est pas une classe : une valeur (un "
        "secteur, un statut), un rôle (une participation en cours), une partie de rapport (chiffres clés) ou une "
        "chose particulière."),
    "Catégorie principale": (
        "L'une des 8 à 15 grandes classes en haut du modèle, choisies en premier. Toutes les autres classes se rangent "
        "sous l'une d'elles, ce qui garde le modèle général et évite des classes trop spécifiques."),
    "Est une sorte de (sous-classe)": (
        "« Tout Livre est un Ouvrage » : la classe plus étroite hérite de tout ce qui est dit de la plus large. À "
        "utiliser seulement si la phrase est toujours vraie. Une partie de quelque chose, un rôle ou une étape n'en est "
        "pas une sorte : c'est une relation."),
    "Attribut": (
        "Une valeur portée par une chose : une date, un montant, un ratio, un texte. « Année de vintage » d'un Fonds. "
        "Il se place sur la classe la plus générale à laquelle il s'applique. Une valeur qui change à chaque période "
        "(valeur nette d'inventaire, TVPI) appartient à une classe datée (une situation trimestrielle), pas au fonds "
        "lui-même, sinon chaque rapport écrase le précédent."),
    "Relation": (
        "Un lien entre deux choses, qui se lit comme une phrase d'une classe vers une autre : « un Fonds investit dans "
        "une Entreprise ». Une idée, une relation : deux relations pour le même lien répartissent les faits entre elles "
        "et les questions en manquent la moitié."),
    "Individu (instance)": (
        "Une chose particulière : le fonds « Alpha III », la société « Beta SAS ». Les individus sont les données que "
        "le graphe contiendra. Ils servent d'exemples pendant la construction, mais ne font jamais partie du modèle."),
    "Libellé et synonymes": (
        "Le libellé est le nom montré aux personnes, en français et en anglais ; les synonymes sont les autres "
        "formulations trouvées dans les documents. L'ingestion les utilise tous pour reconnaître les mentions. Un "
        "libellé désigne une seule notion : « Document et rapport » devient « Document », avec « rapport » en synonyme."),
    "Question de compétence": (
        "Une question à laquelle la base de connaissances doit savoir répondre. Les questions testent le modèle : "
        "chacune devient un chemin à travers les classes et les relations. C'est un minimum, pas une limite : le modèle "
        "couvre aussi ce que disent les documents."),
    "Citation source": (
        "Le passage d'un document d'où vient un élément. Une citation marquée comme introuvable n'était pas telle "
        "quelle dans le document : vérifiez l'élément."),
    "Validé (🔒)": (
        "Un élément que vous avez modifié ou validé. Aucune étape automatique ne peut ensuite le changer ou le "
        "supprimer ; vous seul le pouvez."),
    "Doublon possible": (
        "Deux éléments qui veulent peut-être dire la même chose. Gardez-en un : l'autre devient son synonyme, et tout "
        "ce qui l'utilisait est reporté. Indiquez qu'ils sont différents s'ils ne le sont pas."),
    "Essai": (
        "Le modèle sert à lire vos documents une fois, comme le fera l'ingestion. On voit quelles questions renvoient "
        "des données, quels faits le modèle ne sait pas exprimer et quels éléments n'ont jamais servi."),
    "Lien standard": (
        "Un pointeur facultatif d'un de vos éléments vers un terme d'une ontologie publique. Il ne change rien à votre "
        "modèle et la production ne le lit pas ; il aide d'autres systèmes à comprendre vos données."),
}

PAGES: dict[str, dict[str, str]] = {
    "setup": {
        "title": "Entrées",
        "purpose": "Fournir les documents qui décrivent le domaine et les questions auxquelles la base doit répondre.",
        "do": ("Ajoutez 2 à 5 documents représentatifs (rapports, contrats, procédures). Écrivez 5 à 15 questions "
               "comme un utilisateur les poserait, en nommant des choses réelles si utile."),
        "impact": ("Tout en découle. Une sorte de document absente sera absente du modèle ; une question absente "
                   "n'est pas testée."),
    },
    "vocabulary_review": {
        "title": "Vocabulaire",
        "purpose": "Les mots de votre domaine trouvés dans les documents, chacun avec sa nature et une citation source.",
        "do": ("Décochez ce qui n'appartient pas au domaine. Corrigez une nature erronée (classe, attribut, relation, "
               "individu). Fusionnez deux formulations d'une même chose. Ajoutez ce qui manque. Commencez par les "
               "termes à vérifier."),
        "impact": ("Seuls les termes cochés servent ensuite. Un terme écarté ici n'apparaîtra pas dans le modèle ; un "
                   "terme fusionné devient un synonyme que l'ingestion reconnaît toujours."),
    },
    "categories_review": {
        "title": "Catégories principales",
        "purpose": "Les 8 à 15 grandes sortes de choses de votre domaine. Chaque classe détaillée se rangera sous l'une d'elles.",
        "do": ("Vérifiez que chaque catégorie est une sorte de chose (pas une valeur, un rôle ou une partie de "
               "rapport) et qu'il n'en manque pas. Renommez, désactivez ou ajoutez, puis validez."),
        "impact": ("Elles deviennent le haut du modèle, telles que vous les validez. Trop peu de catégories mélangent "
                   "des choses sans rapport ; une catégorie que rien n'utilise est retirée avant publication."),
    },
    "model_review": {
        "title": "Modèle",
        "purpose": "La structure proposée : les classes sous les catégories, leurs attributs, et les relations trouvées "
                   "entre les choses de vos documents.",
        "do": ("Commencez par la liste « À revoir » : doublons, alertes, questions ouvertes. Pour chaque classe, lisez "
               "les phrases (« tout X est un Y », « un X est relié à un Y ») et vérifiez qu'elles sont toujours vraies. "
               "Retirez ce qui est trop spécifique, fusionnez les doublons, ajoutez ce qu'il faut à une question."),
        "impact": ("Vos modifications sont validées et survivent à toute nouvelle rédaction. Valider fige le modèle pour "
                   "l'essai ; vous pouvez y revenir."),
    },
    "final_review": {
        "title": "Essai",
        "purpose": "Le modèle appliqué à vos propres documents, comme le fera l'ingestion.",
        "do": ("Regardez quelles questions renvoient des données et si les exemples de réponse sont justes. Regardez ce "
               "qui n'a pas pu être exprimé : un attribut qui manque souvent vaut la peine d'être ajouté. Décidez des "
               "liens standard si vous en avez besoin."),
        "impact": "Tout changement de structure oblige à relancer l'essai. Valider lance la dernière vérification.",
    },
    "publish_review": {
        "title": "Vérification finale",
        "purpose": "Une dernière vérification de ce qui a pu échapper : doublons, noms de choses particulières, parties "
                   "de rapport, valeurs qui changent à chaque période, catégories inutilisées, mauvaise langue.",
        "do": "Décochez toute correction avec laquelle vous n'êtes pas d'accord, puis publiez.",
        "impact": ("Les corrections cochées sont appliquées en votre nom et listées dans le rapport. Publier écrit le "
                   "fichier OWL utilisé par l'ingestion."),
    },
    "published": {
        "title": "Publié",
        "purpose": "Le fichier d'ontologie, le schéma d'extraction et le rapport.",
        "do": "Téléchargez les fichiers, ou revenez à une étape pour améliorer le modèle et publier à nouveau.",
        "impact": "L'ingestion utilise désormais ce fichier OWL.",
    },
}


def page(stage: str) -> str:
    """Aide en Markdown pour une étape."""
    h = PAGES.get(stage)
    if not h:
        return ""
    return f"**À quoi sert cette étape.** {h['purpose']}\n\n**Que faire.** {h['do']}\n\n**Ce que cela change.** {h['impact']}"
