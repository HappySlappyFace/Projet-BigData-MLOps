# RepoInsight — Contexte complet du projet Big Data / MLOps

> **Document de contexte destiné à Claude.** Il décrit le sujet retenu, les exigences du cours, les fonctionnalités envisagées, l'architecture cible, les choix techniques possibles, les contraintes de sécurité et la démarche de réalisation. Il doit servir de référence pour les prochaines analyses et décisions techniques.

---

## 1. Identité du projet

- **Nom de travail :** RepoInsight
- **Équipe :** Ayman REBAI et Fares KHLAIFI
- **Dépôt GitHub de l'équipe :** <https://github.com/HappySlappyFace/Projet-BigData-MLOps>
- **Module :** Big Data, en coordination avec le module MLOps
- **Échéance annoncée dans le cours :** synthèse du projet et soutenance en février (année universitaire 2026-2027, à confirmer avec le calendrier officiel).
- **Nature du projet :** plateforme Big Data intégrant analyse de code, traitement du langage naturel, Machine Learning et pratiques MLOps.

### Objectif final retenu — à préserver

**Une plateforme intelligente d'évaluation de la qualité, de la maintenabilité et de la facilité de prise en main des repositories GitHub.**

Cet objectif est le périmètre fonctionnel directeur du projet. Les choix d'architecture et les fonctionnalités doivent le servir, sans le transformer en simple outil de recommandation de dépôts, en simple tableau de bord SonarQube ou en simple classificateur de README.

### Description synthétique

RepoInsight permet à un utilisateur de soumettre l'URL d'un repository GitHub public. La plateforme collecte les informations pertinentes, examine sa documentation, analyse statiquement son code avec SonarQube et, lorsque cela est nécessaire et autorisé, exécute des opérations de build ou de test dans un environnement isolé. Elle combine ensuite ces informations avec des modèles de Machine Learning pour produire une évaluation explicable de la qualité, de la maintenabilité et de la facilité de prise en main du repository, accompagnée de constats et de recommandations d'amélioration.

Les analyses d'exécution ne doivent jamais être réalisées directement sur la machine hôte avec du code provenant d'un dépôt non fiable.

---

## 2. Origine et exigences du cours

Le sujet s'inscrit dans le projet commun Big Data / MLOps présenté dans le support de cours `AAG_v0.2_complete_topic_modeling.pptx.pdf` (19 pages).

Le support présente l'objectif général suivant : concevoir et déployer une architecture modulaire permettant de :

1. collecter des données ;
2. stocker ces données ;
3. nettoyer et préparer ces données ;
4. les exploiter pour concevoir un service reposant sur un modèle d'apprentissage automatique ;
5. automatiser l'évaluation et le réapprentissage des modèles.

Le cas d'usage général du cours s'appuie sur des données issues de l'API GitHub, éventuellement enrichies par d'autres sources.

### Les trois étapes attendues

#### Step 1 — Ingestion et visualisation des données

Le projet doit mettre en place une chaîne de bout en bout pour collecter, traiter et stocker les données issues de GitHub. Un dashboard doit permettre de restituer les données et de comparer des informations à travers des visualisations et des métriques.

Contraintes indiquées dans le support :
- stockage adapté (les exemples du cours incluent MySQL, MongoDB, Elasticsearch, Firestore ou BigTable) ;
- dashboard de visualisation ;
- containerisation ;
- anticipation de l'arrivée continue des données et du traitement en temps réel ou quasi réel.

#### Step 2 — Valorisation par l'intelligence artificielle

Le projet doit proposer un service qui exploite les données collectées et qui répond à un besoin identifiable d'une entreprise, d'une association, d'une organisation ou d'un particulier.

Contrainte explicite : déployer un modèle de Machine Learning alimenté par les données et évaluer ce modèle.

#### Step 3 — Évaluation, monitoring et amélioration continue

Le projet doit assurer le suivi des performances du ou des modèles déployés. Le support évoque notamment :
- une évaluation qui peut être continue ;
- des réapprentissages déclenchés automatiquement selon les résultats de l'évaluation ;
- le monitoring des données afin de détecter leur évolution et de déclencher éventuellement un réapprentissage ;
- la possibilité d'un modèle de type streaming ;
- l'intégration de la pipeline, l'évaluation/réapprentissage continu et la containerisation.

### Livrables annoncés par le cours

Pour l'évaluation du projet en février :
- un court rapport technique expliquant l'architecture, les choix, les modèles et le fonctionnement ;
- un repository GitHub accompagné d'un README permettant de comprendre et d'utiliser le projet ;
- une soutenance vérifiant la compréhension des étapes, la justification des choix techniques et architecturaux, et le fonctionnement réel des composants.

Le support annonce une répartition de 50 % pour l'épreuve théorique et 50 % pour l'évaluation du projet.

### Conseils du professeur à respecter

- développer de manière itérative ;
- commencer par une pipeline simple qui fonctionne, puis l'enrichir ;
- consacrer du temps à la qualité et à la visualisation des données ;
- anticiper les arrivées continues/streaming ;
- évaluer sérieusement le modèle et anticiper ses mises à jour ;
- prévoir le déploiement ;
- maintenir un repository clair montrant la contribution progressive des membres de l'équipe.

L'utilisation de l'IA est autorisée. Le support recommande de consulter les enseignants pendant les AAG et mentionne la possibilité d'utiliser Azure ou une autre plateforme avec des crédits étudiants.

**Important :** le support contient un exemple détaillé de Topic Modeling/BERTopic pour cartographier les repositories IA. Cet exemple illustre une architecture possible, mais RepoInsight a un objectif applicatif différent. Il ne faut pas transformer le projet en simple reproduction de cet exemple.

---

## 3. Problématique et valeur apportée

### Problématique proposée

Lorsqu'un développeur ou une organisation découvre un repository GitHub, il est difficile d'estimer rapidement si le projet est bien documenté, si son code est maintenable, si les tests et la configuration permettent de le prendre en main, et quels problèmes risquent de rendre son adoption coûteuse.

Les informations utiles sont dispersées entre le README, l'arborescence, les fichiers de configuration, le code source, les tests, les résultats d'analyse statique et les métadonnées GitHub.

**Comment agréger et analyser ces informations pour fournir une évaluation cohérente, traçable et explicable de la qualité, de la maintenabilité et de la facilité de prise en main d'un repository GitHub ?**

### Utilisateurs visés

- développeurs qui évaluent une bibliothèque ou un projet open source avant de l'adopter ;
- équipes techniques qui réalisent une première analyse d'un repository ;
- responsables techniques qui souhaitent repérer les lacunes documentaires et les risques de maintenance ;
- enseignants ou étudiants qui souhaitent comparer des projets sur une grille d'analyse explicite.

### Valeur apportée

RepoInsight doit aller au-delà de l'affichage brut des métriques SonarQube. La plateforme doit rapprocher plusieurs dimensions :

1. **Documentation et onboarding :** le repository explique-t-il ce qu'il fait et comment l'installer, le configurer, le lancer et le tester ?
2. **Qualité du code :** quels bugs potentiels, code smells, duplications et problèmes de sécurité statique sont détectés ?
3. **Maintenabilité :** la complexité, la duplication, la structure et les indicateurs disponibles suggèrent-ils que le code sera raisonnablement facile à modifier ?
4. **Tests et exécution :** les tests ou builds peuvent-ils être lancés dans un environnement contrôlé ? Quels résultats sont disponibles ?
5. **Évaluation explicable :** quels éléments contribuent au résultat, quelles limites empêchent de conclure et quelles améliorations sont prioritaires ?

---

## 4. Périmètre fonctionnel envisagé

Le périmètre doit rester réaliste pour une équipe de deux personnes. Le MVP doit couvrir une chaîne complète sur un corpus limité avant d'ajouter des fonctionnalités avancées.

### 4.1 Entrée utilisateur

L'utilisateur soumet une URL de repository GitHub public. La plateforme vérifie la forme de l'URL, récupère les informations accessibles et affiche l'état de l'analyse.

Le MVP ne doit pas commencer par crawler tout GitHub. Il est préférable de traiter des repositories soumis par l'utilisateur et/ou un corpus de test contrôlé.

### 4.2 Collecte GitHub

Données candidates :
- identifiant du repository, `owner`, `name`, `full_name` et URL ;
- description, topics et langage principal ;
- langages détectés par GitHub ;
- dates de création, de mise à jour et de dernière activité ;
- nombre de stars et de forks ;
- branche principale, licence et statut archivé ;
- README et éventuels fichiers de documentation ;
- arborescence et fichiers de configuration utiles ;
- présence de tests, de fichiers de dépendances et de workflows CI/CD.

Les commits, issues, pull requests et informations de contribution peuvent enrichir l'analyse ultérieurement, mais ne sont pas indispensables au premier MVP.

Contraintes de collecte :
- gérer la pagination et les limites de requêtes (rate limits) de GitHub ;
- gérer les erreurs HTTP, repositories supprimés ou privés, README absents et fichiers volumineux ;
- conserver la date et la source de chaque collecte ;
- éviter les doublons ;
- ne collecter que les informations nécessaires au cas d'usage ;
- respecter les conditions d'utilisation de GitHub et les licences des projets analysés.

### 4.3 Analyse de la documentation — Documentation Intelligence

Analyser le README et les documents associés pour rechercher notamment :
- présentation et objectif du projet ;
- fonctionnalités principales ;
- prérequis et versions requises ;
- procédure d'installation ;
- configuration et variables d'environnement décrites (sans collecter ni afficher leurs valeurs secrètes) ;
- commandes de lancement ;
- exemples d'utilisation ;
- documentation des API ou composants importants, lorsqu'elle existe ;
- procédure de test ;
- contribution, licence et liens utiles.

Le traitement NLP peut inclure :
- extraction et nettoyage du Markdown ;
- détection de langue ;
- segmentation en sections ;
- extraction de caractéristiques textuelles ;
- TF-IDF et/ou embeddings ;
- classification de la complétude ou de la qualité documentaire.

Les blocs de code doivent être traités séparément du texte explicatif afin de limiter le bruit.

La qualité documentaire doit être évaluée selon une grille explicite et reproductible, pas uniquement selon la longueur du README.

### 4.4 Analyse statique du code — SonarQube

SonarQube est envisagé comme moteur externe d'analyse statique. Il fournit des résultats que RepoInsight collecte et interprète.

Indicateurs potentiellement exploitables, selon le langage, la version, l'édition et la configuration :
- bugs détectés ;
- vulnerabilities et security hotspots, selon les fonctionnalités disponibles ;
- code smells ;
- duplication ;
- complexité ;
- couverture de tests lorsqu'un rapport de couverture compatible est produit et importé ;
- métriques de maintenabilité ;
- Quality Gate et détails des conditions non respectées.

Points importants :
- SonarQube est un outil d'analyse statique, pas notre modèle de Machine Learning.
- Une analyse statique n'exécute pas le programme comme un utilisateur le ferait.
- Les métriques SonarQube dépendent du langage et de la configuration ; une métrique absente ne doit pas être considérée automatiquement comme une mauvaise valeur.
- Il faut distinguer les résultats de l'outil, les indicateurs dérivés par RepoInsight et les prédictions de nos modèles.
- Commencer avec un ou deux langages bien supportés (par exemple Python et JavaScript/TypeScript), puis élargir si le temps et les tests le permettent.

### 4.5 Builds et tests dans un environnement isolé

L'équipe souhaite utiliser des machines virtuelles pour exécuter les builds ou les tests des repositories analysés, car leur code doit être considéré comme non fiable.

Cette fonctionnalité est distincte de l'analyse statique SonarQube et peut être activée uniquement lorsque l'environnement sécurisé est disponible.

Fonctionnement envisagé :
1. récupérer le code source sans lancer de script du repository sur l'hôte ;
2. préparer un environnement temporaire à partir d'une image connue ;
3. transférer le code dans l'environnement isolé ;
4. exécuter uniquement les commandes autorisées et configurées pour le langage/projet ;
5. collecter les logs et les résultats de build/tests ;
6. détruire la VM ou revenir à un état propre après la tâche.

Technologies à étudier :
- KVM/QEMU pour des VMs Linux ;
- Firecracker comme piste de micro-VM si l'infrastructure le permet ;
- mécanisme de provisioning et de nettoyage automatisé.

**Ne pas supposer qu'un VPS quelconque autorise la virtualisation imbriquée.** Il faut vérifier avec le fournisseur que KVM ou les extensions de virtualisation nécessaires sont accessibles. Firecracker nécessite également un environnement compatible. La disponibilité réelle de ces fonctions doit être testée avant de choisir ou de payer un hébergement.

Mesures de sécurité minimales à concevoir :
- VM éphémère, image de base propre et environnement réinitialisé entre les tâches ;
- utilisateur non privilégié dans la VM ;
- quotas CPU, mémoire, disque et durée d'exécution ;
- réseau désactivé par défaut ou limité à une liste d'autorisation nécessaire ;
- aucun secret, token GitHub ou identifiant d'infrastructure dans la VM ;
- aucun accès aux sockets Docker, au système de fichiers de l'hôte ou aux métadonnées cloud ;
- séparation entre le service web, l'orchestrateur et les workers d'exécution ;
- journalisation contrôlée et limitation de la taille des logs ;
- arrêt forcé et destruction de l'environnement à expiration du délai ;
- vérification des archives, taille et chemins lors de l'extraction ;
- ne pas exécuter automatiquement des scripts arbitraires avec des privilèges élevés.

Une VM réduit le risque mais ne garantit pas une sécurité absolue. La sécurité doit être conçue en profondeur et testée. Si les ressources de l'infrastructure ne permettent pas une VM sécurisée, désactiver l'exécution et conserver l'analyse statique plutôt que d'exécuter du code non fiable sur l'hôte.

### 4.6 Évaluation et recommandations

La plateforme doit présenter :
- les résultats bruts provenant de GitHub et de SonarQube ;
- les indicateurs calculés par RepoInsight ;
- les prédictions du ou des modèles ML ;
- les informations indisponibles ou non évaluées ;
- les recommandations associées aux constats.

Exemples de recommandations :
- ajouter des instructions d'installation ;
- documenter les prérequis et la configuration ;
- fournir un exemple d'utilisation ;
- réduire une duplication détectée ;
- simplifier une fonction trop complexe ;
- ajouter ou compléter des tests ;
- corriger des problèmes identifiés par l'analyse statique.

Les recommandations doivent être liées à des preuves (section README absente, métrique SonarQube, rapport de test, etc.). Ne pas générer de conseils non justifiés.

### 4.7 Dashboard

Le dashboard doit permettre :
- de soumettre une URL de repository ;
- de suivre l'état de collecte et d'analyse ;
- de consulter un rapport par repository ;
- de visualiser documentation, qualité du code, maintenabilité et résultats des tests ;
- de comparer plusieurs repositories lorsque les données sont comparables ;
- de consulter l'historique des analyses et l'évolution des indicateurs.

Les valeurs doivent indiquer leur provenance, leur date et leur statut (mesuré, calculé, prédit, indisponible).

---

## 5. Scores et interprétation — principes à respecter

Le projet pourra présenter plusieurs scores, mais leur définition doit être transparente et validée.

Dimensions possibles :
- **Documentation Readiness** : complétude et qualité de la documentation ;
- **Code Quality** : indicateurs d'analyse statique ;
- **Maintainability** : complexité, duplication, code smells et autres éléments fiables ;
- **Test/Build Evidence** : disponibilité et réussite des tests/builds effectivement exécutés ;
- **Onboarding Readiness** : synthèse de la facilité de compréhension, d'installation, de configuration et de lancement.

Un score global éventuel ne doit pas être inventé arbitrairement. Il faut :
1. définir les sous-indicateurs ;
2. normaliser les valeurs de manière cohérente ;
3. définir et justifier les pondérations ;
4. traiter les données manquantes sans les assimiler à zéro ;
5. préciser les langages et cas où les comparaisons sont valides ;
6. évaluer la cohérence du score sur un jeu de repositories annotés ou évalués manuellement.

Ne pas affirmer qu'un repository est « sûr » simplement parce qu'aucune vulnérabilité n'a été détectée. Préférer des formulations comme « aucun problème de cette catégorie détecté par les outils et règles exécutés ».

Ne pas prétendre mesurer directement la facilité réelle de prise en main sans données de référence. Au départ, l'appeler « estimation de la facilité de prise en main » et la définir à partir d'une grille documentée.

---

## 6. Machine Learning — ce qui doit être réellement appris

Le projet doit inclure au moins un modèle ML effectivement entraîné avec des données et évalué. SonarQube, les règles de scoring et le dashboard ne remplacent pas cette exigence.

### Piste principale : classification de la qualité documentaire

Créer un jeu de données de README annotés avec une grille simple, par exemple :
- **Good** : les informations essentielles de prise en main sont présentes et suffisamment claires ;
- **Medium** : certaines informations essentielles sont présentes, mais des éléments importants manquent ou sont incomplets ;
- **Poor** : les informations nécessaires à la compréhension ou au démarrage du projet sont très insuffisantes.

Critères d'annotation à formaliser : présentation, installation, prérequis, configuration, usage, tests et structure de la documentation.

Modèles de base à comparer :
- baseline fondée sur TF-IDF + Logistic Regression ;
- éventuellement TF-IDF + Linear SVM ou Random Forest ;
- embeddings Sentence-Transformers + classificateur comme amélioration si le temps le permet.

Évaluation :
- séparation entraînement/validation/test sans fuite entre repositories ;
- accuracy, precision, recall et F1-score, avec une attention particulière au macro-F1 si les classes sont déséquilibrées ;
- matrice de confusion ;
- analyse des erreurs ;
- comparaison avec la baseline.

L'annotation humaine est nécessaire pour construire une référence crédible. Il faut documenter le nombre de README annotés, les règles, les désaccords et les limites du corpus.

### Pistes secondaires, à ne pas rendre obligatoires avant que le MVP fonctionne

- classification de profils de repositories à partir des caractéristiques documentaires et code ;
- clustering exploratoire de profils ;
- estimation de l'Onboarding Readiness si une vérité terrain suffisante peut être construite ;
- détection de dérive des caractéristiques ou des prédictions.

Attention : si les données annotées sont insuffisantes, préférer un modèle simple et honnêtement évalué plutôt qu'un modèle complexe ou un LLM ajouté artificiellement.

### Séparer clairement les rôles

- **SonarQube :** analyse statique du code et production de métriques/règles ;
- **NLP :** extraction et représentation de la documentation ;
- **ML :** apprentissage d'une classification ou d'une prédiction évaluée ;
- **règles métier :** recommandations directement déclenchées par des constats fiables ;
- **MLOps :** versionnement, suivi, évaluation, monitoring et mise à jour du modèle.

---

## 7. Architecture technique cible — proposition, non verrouillée

Les outils ci-dessous sont des propositions de travail. Ils ne sont pas tous imposés par le professeur et doivent être confirmés en fonction des ressources, du temps et des tests d'intégration.

| Composant | Proposition | Rôle |
|---|---|---|
| Source | GitHub REST API | Collecte des repositories publics |
| Langage principal | Python | Collecte, traitement, API, ML et orchestration |
| Backend | FastAPI (optionnel pour le MVP) | Exposer les fonctions d'analyse |
| Interface | Streamlit pour un MVP | Dashboard et consultation des rapports |
| Orchestration | Airflow, si son coût opérationnel est justifié | Planifier et orchestrer les tâches de collecte/analyse |
| Streaming | Kafka, optionnel | Découpler les événements et les traitements continus si nécessaire |
| Base structurée | PostgreSQL | Métadonnées, analyses, métriques et résultats |
| Stockage brut | Système de fichiers ou stockage objet compatible S3/MinIO | JSON GitHub, README et artefacts bruts |
| Analyse statique | SonarQube + scanner adapté | Bugs, vulnérabilités, code smells, duplication, complexité |
| Exécution isolée | KVM/QEMU ; Firecracker à étudier | Builds et tests en environnement temporaire |
| NLP | scikit-learn et/ou Sentence-Transformers | Analyse et représentation des README |
| ML | scikit-learn en première version | Entraînement et évaluation du classificateur |
| Suivi ML | MLflow | Runs, paramètres, métriques, artefacts et versions de modèles |
| Containerisation | Docker/Compose pour les services de la plateforme | Déploiement reproductible des composants |
| Versionnement | Git/GitHub | Code, documentation et suivi du travail |

### Recommandation de simplicité

Ne pas démarrer en installant simultanément Airflow, Kafka, PostgreSQL, MinIO, SonarQube, MLflow, Streamlit, FastAPI et un hyperviseur. Construire d'abord un flux fonctionnel simple ; ajouter chaque composant quand un besoin précis est démontré.

Un MVP peut commencer avec un collecteur Python, un stockage local ou PostgreSQL, SonarQube, un modèle documentaire simple et Streamlit. L'orchestration, le streaming et les VMs viennent ensuite, selon les exigences et la capacité réelle de l'infrastructure.

---

## 8. Pipeline de bout en bout envisagée

1. L'utilisateur soumet une URL GitHub.
2. Le backend valide l'URL et crée un identifiant d'analyse.
3. Le collecteur récupère les métadonnées et le README via l'API GitHub.
4. Les données brutes sont conservées avec horodatage et provenance.
5. Le repository est récupéré de manière contrôlée pour les analyses qui exigent les fichiers source.
6. Le README est nettoyé, segmenté et transformé en caractéristiques NLP.
7. SonarQube réalise l'analyse statique sur le périmètre de langage supporté.
8. Si l'analyse de build/tests est activée, le code est transféré dans une VM éphémère sécurisée et les commandes autorisées sont exécutées avec quotas.
9. Les résultats sont normalisés et rattachés à l'analyse du repository.
10. Le modèle ML documentaire produit une prédiction et des métriques associées.
11. Le moteur d'évaluation construit le rapport et les recommandations explicables.
12. Le dashboard présente les résultats et l'historique.
13. Les données d'évaluation sont suivies par MLflow ; les dérives et performances sont surveillées.
14. Un réentraînement est déclenché uniquement selon une stratégie définie (nouvelles annotations, volume suffisant, dérive confirmée ou baisse de performance), puis évalué avant promotion.

Le schéma exact pourra évoluer, mais la traçabilité entre repository, version/commit analysé, configuration, modèle et résultats doit être conservée.

---

## 9. MLOps : évaluation, monitoring et réentraînement

### Suivi des expériences

MLflow peut enregistrer :
- version du dataset et du code de préparation ;
- paramètres du modèle ;
- métriques d'entraînement et de validation ;
- artefacts (matrice de confusion, rapports, modèle) ;
- identifiant/version du modèle.

### Monitoring

Surveiller notamment :
- taux d'erreurs de collecte GitHub ;
- fraîcheur des données ;
- taux de README absents ou rejetés ;
- proportion de langages supportés/non supportés ;
- latence et taux d'échec des analyses SonarQube ;
- taux de succès/échec des builds et tests exécutés ;
- latence et erreurs d'inférence ;
- distribution des classes prédites ;
- dérive des caractéristiques textuelles ;
- performance du modèle lorsque de nouvelles annotations de référence deviennent disponibles.

### Réentraînement

Ne pas réentraîner automatiquement le modèle à chaque nouveau repository. Définir des déclencheurs raisonnables : arrivée d'un volume suffisant de nouvelles annotations, dérive confirmée, baisse mesurée de performance ou calendrier contrôlé.

Un modèle candidat doit être évalué sur un jeu de référence avant de remplacer le modèle de production. Une approche Champion/Challenger peut être utilisée si le temps le permet.

---

## 10. Ressources d'hébergement envisagées

Une capture d'écran fournie par l'équipe présente les offres mensuelles suivantes (le nom du fournisseur n'est pas visible dans la capture) :

| Offre | vCPU | RAM | Disque NVMe | Bande passante indiquée | Prix promotionnel affiché |
|---|---:|---:|---:|---:|---:|
| Pack 1 | 1 | 4 Go | 50 Go | 4 To | 5,49 €/mois |
| Pack 2 | 2 | 8 Go | 100 Go | 8 To | 7,79 €/mois |
| Pack 3 | 4 | 16 Go | 200 Go | 16 To | 10,99 €/mois |
| Pack 4 | 8 | 32 Go | 400 Go | 32 To | 21,99 €/mois |

La capture indique un paiement initial pour 24 mois et un tarif de renouvellement supérieur après la période promotionnelle :
- Pack 1 : 131,76 € aujourd'hui, renouvellement indiqué à 11,99 €/mois ;
- Pack 2 : 186,96 € aujourd'hui, renouvellement indiqué à 14,99 €/mois ;
- Pack 3 : 263,76 € aujourd'hui, renouvellement indiqué à 27,99 €/mois ;
- Pack 4 : 527,76 € aujourd'hui, renouvellement indiqué à 49,99 €/mois.

Ces chiffres sont retranscrits de la capture fournie et doivent être revérifiés auprès du fournisseur avant tout achat.

**Point bloquant à vérifier avant de choisir une offre :** la quantité de vCPU/RAM ne prouve pas que le fournisseur autorise KVM, la virtualisation imbriquée ou l'exécution de micro-VM. Demander explicitement si la virtualisation matérielle est disponible, si `/dev/kvm` est accessible et si les conditions du fournisseur autorisent ce type d'usage.

Ne pas recommander ni acheter un plan avant d'avoir vérifié les ressources nécessaires à SonarQube, à la base de données, aux services de la plateforme et à au moins un worker d'analyse isolé. Faire d'abord un test d'installation et de charge minimal.

---

## 11. Périmètre initial recommandé (MVP)

Le MVP doit prouver le fonctionnement réel de toute la chaîne sur un corpus limité, avec un ou deux langages choisis.

### MVP — priorité haute

1. Soumission d'une URL de repository GitHub public.
2. Collecte des métadonnées et du README.
3. Stockage des données et des résultats.
4. Analyse des sections essentielles de la documentation.
5. Analyse SonarQube sur un langage supporté.
6. Constitution d'un petit dataset annoté de README.
7. Entraînement et évaluation d'un modèle ML de classification documentaire.
8. Rapport et dashboard montrant les résultats, leur provenance et leurs limites.
9. Containerisation du parcours principal.
10. Tests d'intégration et documentation d'installation.

### Évolutions — priorité moyenne

- analyse SonarQube de plusieurs langages ;
- historique des analyses et comparaison entre versions/commits ;
- Airflow pour planifier les collectes et analyses ;
- MLflow pour suivre et versionner les expériences ;
- monitoring des données et du modèle ;
- exécution de tests/builds dans une VM éphémère sécurisée.

### Extensions — uniquement si le socle est stable

- Kafka et véritable flux événementiel ;
- micro-VM Firecracker ;
- analyse de davantage de langages ;
- clustering de profils de repositories ;
- prédiction plus avancée de la facilité de prise en main ;
- A/B testing de plusieurs modèles.

Ne pas sacrifier l'intégration et la fiabilité du MVP pour multiplier les technologies.

---

## 12. Risques, limites et décisions à prendre

| Sujet | Risque / question | Décision attendue |
|---|---|---|
| Corpus | Peu de données annotées | Définir un corpus limité mais représentatif et une grille d'annotation |
| Langages | Les outils et métriques diffèrent selon les langages | Commencer avec un ou deux langages |
| SonarQube | Certaines métriques peuvent être absentes ou nécessiter une configuration spécifique | Définir les règles et les champs réellement disponibles |
| Score global | Pondérations arbitraires ou données manquantes | Justifier les pondérations et afficher les limites |
| ML | Risque de présenter un système de règles comme un modèle appris | Entraîner un modèle réel et fournir une évaluation reproductible |
| Exécution de code | Dépôts non fiables et scripts malveillants | VM éphémère isolée, quotas, réseau restreint, aucun secret |
| Hébergement | KVM ou virtualisation imbriquée non disponible | Vérifier le fournisseur avant achat |
| Ressources | SonarQube, stockage, analyse et VM consomment de la mémoire/CPU | Mesurer les besoins et limiter les tâches concurrentes |
| GitHub API | Rate limits et erreurs réseau | Pagination, cache, retries raisonnés et gestion des limites |
| Streaming | Kafka peut ajouter une complexité importante | Démontrer d'abord l'ingestion incrémentale/quasi temps réel, puis décider si Kafka est nécessaire |
| Délais | Périmètre trop large à deux personnes | Prioriser l'end-to-end, intégrer tôt et limiter les extensions |

### Décisions non encore verrouillées

Les éléments suivants restent à décider après un prototype et/ou un échange avec l'enseignant :
- stack définitive du frontend et du backend ;
- choix de la base et du stockage brut ;
- nombre de langages pris en charge ;
- version/édition et mode de déploiement SonarQube ;
- taille et méthode d'annotation du corpus ;
- modèle ML final ;
- formule et pondérations des scores ;
- orchestration Airflow et éventuel usage de Kafka ;
- technologie VM effective (KVM/QEMU, Firecracker ou autre solution approuvée) ;
- hébergeur et plan de ressources ;
- commandes de build/test autorisées pour chaque type de projet.

---

## 13. Plan de travail conseillé

### Phase 1 — Cadrage et preuve de faisabilité

- formaliser la problématique et la grille d'évaluation ;
- sélectionner un corpus de repositories publics ;
- choisir les langages initiaux ;
- vérifier l'API GitHub et les limites ;
- installer SonarQube et analyser manuellement quelques repositories de test ;
- vérifier la faisabilité de l'hébergement et des VMs avant toute dépense.

### Phase 2 — Pipeline minimale

- collecteur GitHub ;
- téléchargement contrôlé des fichiers ;
- extraction du README ;
- stockage ;
- analyse SonarQube ;
- API ou script d'orchestration ;
- rapport simple.

### Phase 3 — Modèle ML documentaire

- annotation d'un corpus ;
- baseline TF-IDF + classificateur ;
- comparaison des modèles ;
- évaluation et analyse des erreurs ;
- enregistrement des expériences avec MLflow si intégré.

### Phase 4 — Interface et intégration

- dashboard ;
- rapport explicable ;
- gestion des analyses et historique ;
- tests fonctionnels et d'intégration ;
- containerisation.

### Phase 5 — Sécurité et MLOps

- ajouter progressivement l'exécution isolée si l'infrastructure est validée ;
- limiter et tester les ressources ;
- monitoring ;
- stratégie de réentraînement ;
- démontrer la mise à jour du pipeline.

### Phase 6 — Livraison

- README complet ;
- guide d'installation et d'utilisation ;
- rapport technique ;
- diagramme d'architecture ;
- résultats d'évaluation du modèle ;
- démonstration reproductible ;
- préparation des questions de soutenance.

---

## 14. Instructions de travail pour Claude

Tu interviens comme assistant technique et architectural du projet RepoInsight.

### Référence fonctionnelle

- Préserver l'objectif officiel : **« Une plateforme intelligente d'évaluation de la qualité, de la maintenabilité et de la facilité de prise en main des repositories GitHub. »**
- Préserver le rôle de SonarQube comme outil d'analyse statique, et celui des VMs comme environnement d'exécution isolé.
- Ne pas réduire le projet à un dashboard qui affiche les métriques SonarQube.
- Ne pas transformer le sujet en recommandation de repositories, prédiction d'issues ou Topic Modeling classique.

### Méthode attendue

- Commencer par comprendre l'existant du repository GitHub avant de proposer des changements.
- Distinguer clairement les exigences du professeur, les décisions déjà retenues, les propositions et les hypothèses.
- Ne pas inventer de fichiers, de fonctionnalités ou de résultats qui n'existent pas.
- Privilégier une solution simple, testable et intégrée plutôt qu'une architecture surdimensionnée.
- Construire une pipeline fonctionnelle de bout en bout avant d'ajouter de nouveaux services.
- Pour chaque proposition technique importante, expliquer brièvement son utilité, ses coûts, ses limites et les alternatives.
- Ne pas introduire une technologie uniquement pour enrichir la stack.
- Ne pas prétendre qu'un modèle ML existe ou fonctionne tant qu'il n'a pas été entraîné et évalué sur des données identifiées.
- Ne pas inventer des scores, des résultats SonarQube ou des mesures de performance.
- Conserver la traçabilité des données, des commits analysés, des paramètres, des versions de modèle et des résultats.
- Fournir des commandes reproductibles, des tests et une documentation claire pour toute fonctionnalité développée.

### Exigences de sécurité non négociables

- Ne jamais exécuter du code provenant d'un repository public non fiable directement sur la machine hôte.
- Ne pas exposer de tokens, secrets, clés SSH ou variables sensibles aux environnements d'exécution.
- Ne pas lancer automatiquement des scripts arbitraires avec des privilèges élevés.
- Vérifier les limites CPU, RAM, disque, temps et réseau de toute exécution isolée.
- Si l'isolation VM n'est pas réellement disponible, désactiver l'exécution de code et signaler clairement la limitation.
- Distinguer analyse statique, build, tests et exécution dynamique dans le code, l'architecture et les rapports.

### Format des réponses techniques souhaité

Lorsqu'une tâche de développement est demandée :
1. résumer le but et les fichiers concernés ;
2. inspecter l'existant avant modification ;
3. proposer l'implémentation minimale cohérente avec l'architecture ;
4. fournir le code complet nécessaire, sans pseudo-code présenté comme fonctionnel ;
5. ajouter ou mettre à jour les tests ;
6. indiquer les commandes exactes pour lancer et vérifier ;
7. signaler les limites et les décisions encore ouvertes.

En cas de doute sur une décision qui n'est pas définie dans ce document, proposer une option raisonnable et expliciter qu'il s'agit d'une proposition, sans modifier silencieusement l'objectif du projet.

---

## 15. Résumé court à garder en tête

RepoInsight est un projet Big Data / IA / MLOps fondé sur les données GitHub. Il doit aider à évaluer un repository sous trois angles principaux : sa qualité, sa maintenabilité et sa facilité de prise en main.

La plateforme combine :
- collecte GitHub et stockage des données ;
- analyse NLP de la documentation ;
- analyse statique du code via SonarQube ;
- builds/tests éventuels dans des VMs temporaires isolées ;
- un ou plusieurs modèles ML réellement entraînés et évalués ;
- dashboard et recommandations explicables ;
- pratiques MLOps pour suivre, évaluer, versionner et réentraîner les modèles.

Le projet est réalisé par deux étudiants. La priorité est une pipeline de bout en bout réellement fonctionnelle, sécurisée, reproductible et démontrable, pas une accumulation de technologies.
