# Client-supplied cover images — book matching report

**Phase 3 of the client-image cover task.** Produced *before* any production
change. Nothing below has been uploaded or applied yet: only `high`-confidence
matches go on to Phase 4, and every other image is listed here for a human.

Images are read from `client-covers-incoming/` read-only — never renamed, moved
or deleted. **Filenames were never used to identify a book**: all 98 are WhatsApp
camera names (`WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg`) carrying no title,
ISBN or CODE. Identification is from OCR of the artwork plus catalogue matching.

## Summary

| Metric | Count |
|---|---:|
| Total images received | **98** |
| Readable images | 98 / 98 |
| Successfully identified (high confidence) | **53** |
| — of which exact **ISBN** match | 0 |
| — of which title + author match | 53 |
| Ambiguous (two or more books fit) | 5 |
| Needs review — medium confidence | 22 |
| Needs review — low confidence | 15 |
| Images with too little readable text | 0 |
| Books not found in production | 3 |
| Duplicate images (identical bytes) | 1 |
| Images pointing at a book another image already targets | 4 |

Confidence is *high* only when the book's identity is **proven**: an ISBN printed
on the cover, or a title whose distinctive words all agree together with the
author and no catalogue sibling explains the cover as well. A vague title
similarity, a shared series prefix (`QUICK REVIEW SERIES FOR BDS 4TH YEAR …`), or
a tie between two records is never high confidence.

## Decision counts

| Status | Confidence | Images |
|---|---|---:|
| ambiguous | medium | 5 |
| matched | high | 53 |
| not_found | none | 3 |
| review | low | 15 |
| review | medium | 22 |

## Every image

| Image filename | Detected title | Detected ISBN | Matched production book | Confidence | Status |
|---|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.06 PM (1).jpeg` | MOSBY ELSEVIER ENDODONTICS PREP MANUAL FOR UNDERGRADUATE | — | ENDODONTICS PREP MANUAL FOR UNDERGRADUATES — HEGDE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.06 PM (2).jpeg` | NEA RIG ELSEVIER 5TH EDITION ENDODONTICS PRINCIPLE SAND  | — | ENDODONTICS PRINCIPLES AND PRACTICE 5TH ED — TORABINEJAD | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUITS KATSON BOOKS DRMOSEQ 3 B | — | ELECTRONIC DEVICES AND CIRCUITS — MITHAL | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.07 PM.jpeg` | COMPLIMENTARY E BOOK WITH DIGITAL RESOURCES ATWWW MED EN | — | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK WITH DIGITAL  | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.08 PM.jpeg` | TEXT BOOKOF ORTHODONTICS SANDEEP GOYAL CBS CBS PUBLISHER | — | TEXTBOOK OF ORTHODONTICS — GOYAL | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM (1).jpeg` | ILLUSTRATED PAEDIATRIC DENTISTRY PR CHOCKALINGAM WOLTERS | — | ILLUSTRATED PAEDIATRIC DENTISTRY — CHOCKALINGAM | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM (2).jpeg` | COMPLIMENTARY ONLINE STUDENT RESOURCE MCQS INCLUDING IMA | — | TEXTBOOK OF DENTAL MATERIALS (COMPLIMENTARY ONLINE STUDENT | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM.jpeg` | COM PLIHENTARYE BOOK RCES ATWWW MED ENACT COM CLINICAL C | — | CLINICAL CRANIO MAXILLOFACIAL SURGERY (COMPLIMENTARY E-BOO | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.10 PM (1).jpeg` | ELSIVIER QUICK REUIEW SERIES FOR BDS 4TH YEAR PAEDODONTI | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR PAEDODONTICS (WITH LA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.10 PM.jpeg` | QUICK REUIEW SERIES FOR BDS 4TH YEAR ORAL AND MAXILLOFAC | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORAL AND MAXILLOFACIA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg` | ELSEVIER S FOR QUICK REVIEW SERIES BDS 4THYEAR ORTHODONT | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS WITH LAS | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM (1).jpeg` | S FOR QUICK REVIEW SERIES BDS 4TH YEAR PROSTHODONTICS BA | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR PROSTHODONTICS WITH L | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM.jpeg` | ELSEVIER MOSBY S REVIEW FOR THE NBDE SE PART ONE ED 920N | — | MOSBY'S REVIEW FOR THE NBDE PART ONE 2ND ED — DOWD | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (1).jpeg` | FOR QUICK REVIEW SERIES BDS 4TH YEAR CONSERVATIVE DENTIS | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR CONSERVATIVE DENTISTR | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg` | COMPLIMENTARY EBOOK WITH DIGITAL RESOURCES ATWWW MED ENA | — | PATHOLOGY ILLUSTRATED WITH ONLINE ACCESS 8TH ED — ROBERTS | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM.jpeg` | ELSEVIER FOR QUICK REVIEW SERIES BDS 4TH YEAR ORAL MEDIC | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORAL MEDICINE AND ORA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.16 PM.jpeg` | THOROUGHLY REVISED AND UPDATED MULTIPLE CHOICE QUESTIONS | — | MASTERING THE BDS 3RD YEAR (LAST 20 YEARS SOLVED QUESTIONS | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM (1).jpeg` | COMPLIMENTARY EBOOK WITH DIGITAL RESOURCES FOR QUICK REV | — | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDIC | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM.jpeg` | LIM EHTARY E BOOK WITH DIGITAL RES OUREES 3RD EDITION FO | — | HUMAN ANATOMY & PHYSIOLOGY 3RD ED — AMERMAN | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM (1).jpeg` | EBSITEWWW JAY PEEBROTHERS COM FORDETAILED INFORM ATIONON | — | ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS (WITH COLOUR ATL | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg` | COM PLIMENTARYE BOOK WITH DIGITAL RESOURCES ATWWW MED EN | — | TEXTBOOK OF ENDODONTICS WITH CD — DABAS | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg` | CDNPLIMENTARY EBOOK WITH DIGITAL RESOURCES ATWWW MED ENA | — | ENDODONTICS PRINCIPLES AND PRACTICE (COMPLIMENTARY E-BOOK  | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM (1).jpeg` | HORME ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS NEUROANA | — | ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS — SELVAKUMARI | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM (2).jpeg` | SRI LANKAONLY FOR SALEINBANGLADESHBHUTANNDIAMACOIVESMEPP | — | ORAL PATHOLOGY CLINICAL PATHOLOGIC CORRELATIONS 7TH ED — R | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM.jpeg` | S FOR QUICK REVIEW SERIES BDS 4TH YEAR CONSERVATIVE DENT | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR CONSERVATIVE DENTISTR | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM (1).jpeg` | ECT ELSEVIER ELIMI PERIODONTOLOGY EXAM PRE PARATORYMANUA | — | CONSERVATIVE DENTISTRY EXAM PREPARATORY MANUAL FOR UNDERGR | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM.jpeg` | ORTHODONTICS PREP MANUAL FOR UNDERGRADUATES SRIDHAR PREM | — | ORTHODONTICS PREP MANUAL FOR UNDERGRADUATES 3RD ED — PREMK | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM (1).jpeg` | BHUTAN INDIA MALDIVES NEPAL PAKISTAN AND SBILA ELIMIN TE | — | TEN CATE'S ORAL HISTOLOGY DEVELOPMENT, STRUCTURE, AND FUNC | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM.jpeg` | ELSEVIER MCQS MULTIPLE CHOICE QUESTIONS IN PEDIATRIC DEN | — | MCQS (MULTIPLE CHOICE QUESTIONS) IN PEDIATRIC DENTISTRY 2N | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.27 PM.jpeg` | COMPLIMENTARY EBOOK WITH DIGITAL RESOURCES FOR QUICK REV | — | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDIC | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (1).jpeg` | COMPLIMENTARY EBOOK AT WWW MED ENACT COM RIGH SFOR QUICK | — | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDIC | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg` | COMPLIMENTARY E BOOK WITH DIGITAL RESOURCES 3RD EDITION  | — | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDIC | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM.jpeg` | EPALI ELSEVIER 12TH EDITION PHILLIPS SCIENCE OF DENTAL M | — | PHILLIPS' SCIENCE OF DENTAL MATERIALS 12TH ED — ANUSAVICE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.30 PM (1).jpeg` | CASTERN DITIEN ELECTRONIC MODERN INSTRUMENTATION AND MEA | — | MODERN ELECTRONIC INSTRUMENTATION AND MEASUREMENT TECHNIQU | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.30 PM.jpeg` | ELSEVIER S FOR QUICK REVIEW SERIES BDS 4TH YEAR ORTHODON | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS WITH LAS | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.31 PM.jpeg` | FOR QUICK REVIEW SERIES BDS 4TH YEAR COMMUNITY DENTISTRY | — | QUICK REVIEW SERIES FOR BDS 4TH YEAR COMMUNITY DENTISTRY W | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg` | COMPLIMENTARY E BOOKITH DIGITAL RESOURCES ATWWW MED ENAC | — | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK WITH DIGITAL  | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.33 PM.jpeg` | TH DATA AND COMPUTER COMMUNICATIONS 10TH EDITION PEARSON | — | DATA AND COMPUTER COMMUNICATIONS 10TH ED. — STALLINGS | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` | ACCORDING TO THE NEW SYLLABUS QUANTITY SURVEYING CIVIL 2 | — | SURVEYING (VOLUME-1) 4TH ED — DUGGAL | none | Not found in production |
| `WhatsApp Image 2026-12-08 at 8.47.34 PM.jpeg` | GLOBAL EDITION EDITION AND FOR 00101001010110010010010 1 | — | COMPUTER NETWORKS 6TH ED — TANENBAUM | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg` | O 3TH EDITION DISCRETE TIME SIGNAL PROCESSING ALAN V OPP | — | DISCRETE-TIME SIGNAL PROCESSING 3RD ED — OPPENHEIM | medium | Ambiguous — several books fit |
| `WhatsApp Image 2026-12-08 at 8.47.35 PM.jpeg` | NEONLY SOFTWARE ENGINEERING 10E 010 0100 01001000100010  | — | SOFTWARE ENGINEERING 10TH ED. — SOMMERVILLE | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.36 PM.jpeg` | 8051 THE8 MICROCONTROLLER EMBEDDED AND SYSTEMS USING ASS | — | THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USING ASSEMB | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | EONSTRUCION 3 METRIC W B MCKAY 5TH EDITION PEARSON ALWAY | — | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED — MCKAY | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM.jpeg` | POWER THISE MANU TOR ELECTRONICS 4TH EDITION DEVICES CIR | — | POWER ELECTRONICS: DEVICES, CIRCUITS AND APPLICATIONS, 4TH | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.40 PM (1).jpeg` | EDITION O 5TH EDITION MODERN CONTROL ENGINEERING KATSUHI | — | MODERN CONTROL ENGINEERING 5TH ED. — OGATA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg` | EDITION GLOBAL EDITION MAN MALAY ELECTRONICS FUNDAMENTAL | — | ELECTRONICS FUNDAMENTALS: CIRCUITS, DEVICES & APPLICATIONS | medium | Ambiguous — several books fit |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM (1).jpeg` | NETWORK MANAGEMENT PRINCIPLES AND PRACTICE 2TH EDITION M | — | NETWORK MANAGEMENT PRINCIPLES AND PRACTICE 2ND ED — SUBRAM | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM.jpeg` | CENGAGE 2TH EDITION SOH RH8C2 MECHATRONICS SYSTEM DESIGN | — | MECHATRONICS SYSTEM DESIGN 2ND ED — SHETTY | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.43 PM (1).jpeg` | EDITION THIS MANU ONLY A M NEVILLE PROPERTIES OF CONCRET | — | PROPERTIES OF CONCRETE 5TH ED. — NEVILLE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.43 PM.jpeg` | EL ELECTRONIC DEVICES CIRCUIT THEORY AND ROBERT L BOYLES | — | ELECTRONIC DEVICES AND CIRCUIT THEORY 11TH ED.. — BOYLESTA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.46 PM (1).jpeg` | STEEL STRUCTURES ZAHID AHMAD SIDDIQI 4TH EDITION | — | STEEL STRUCTURES 4TH ED — SIDDIQI | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.46 PM.jpeg` | THE 8051 UTHO MICROCONTROLLER EMBEDDED AND SYSTEMS USING | — | THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USING ASSEMB | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE ONLIN ERESOURCE | — | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIO | none | Not found in production |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM (2).jpeg` | LRFD STEEL DESIGN AIDS 4TH EDITION ZAHID AHMAD SIDDIQI | — | LRFD STEEL DESIGN AIDS 4TH ED — SIDDIQI | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM.jpeg` | PEARSON EDUCATION ELECTRONIC DEVICES AND CIRCUITS 6TH ED | — | ELECTRONIC DEVICES AND CIRCUITS WITH CD 6TH ED — BOGART | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg` | CONCRETE STRUCTURES PART I 4TH EDITION ZAHID AHMAD SIDDI | — | CONCRETE STRUCTURES PART-I 4TH ED — SIDDIQI | medium | Ambiguous — several books fit |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (2).jpeg` | TAMB SHAH BILERAL EVOLUTION OFTOWN PLANNING IN PAKISTAN  | — | EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC REF | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg` | CONCRETE STRUCTURES PART II 4TH EDITION ZAHID AHMAD SIDD | — | CONCRETE STRUCTURES PART-II 4TH ED — SIDDIQI | medium | Ambiguous — several books fit |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM (1).jpeg` | LBOD DRAINAGE OF IRRIGATED LANDS PROF DR LQBAL ALI DR BA | — | DRAINAGE OF IRRIGATED LANDS (LBOD) — IQBAL ALI | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM.jpeg` | 5TH EDITION 2015 IRRIGATION AND HYDRAULIC STRUCTURES THE | — | IRRIGATION & HYDRAULIC STRUCTURES THEORY, DESIGN AND PRACT | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.50 PM.jpeg` | N TO 2TH EDITION SYSTEMS SIGNALS AND ALANV OPPENHEIM ALA | — | SIGNALS AND SYSTEMS 2ND ED — OPPENHEIM | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.51 PM.jpeg` | EDITION MAN UFACTUREDI AND IS THIS ONLY DIGITAL TSALE TO | — | DIGITAL IMAGE PROCESSING 4TH ED. — GONZALEZ | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.52 PM.jpeg` | THIS EDITION IS AUTHORIZED ONLY INPAKISTAN AAND IS GLOBA | — | INTRODUCTION TO ROBOTICS MECHANICS AND CONTROL 4TH ED — CR | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM (1).jpeg` | CIRCULATION EDITION COMMUNICATION TECH NICALS PROCESS AN | — | TECHNICAL COMMUNICATION PROCESS AND PRODUCT 8TH ED — GERSO | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM.jpeg` | WILEY INDIAEDITION FLUID MECHANICS ROBERT W FOX ALAN T M | — | FLUID MECHANICS 9TH ED — FOX | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.47.54 PM.jpeg` | DATABASE SYSTEMS A PRACTICAL APPROACH TO DESIGN IMPLEMEN | — | DATABASE SYSTEMS A PRACTICAL APPROACH TO DESIGN, IMPLEMENT | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg` | EDITION SAMS 4TH ROBERT LAFORE OBJECT ORIENTED PROGRAMMI | — | OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED — LAFORE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.56 PM.jpeg` | GLOBAL EDITION COMPUTER SECURITY PRINCIPLES AND PRACTICE | — | COMPUTER SECURITY PRINCIPLES AND PRACTICE 5TH ED. — STALLI | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg` | FUN DAMENTALSOF 7TH EDITION DATA BASESYSTEMS RAMEZELMASR | — | PRACTICE TESTS PLUS WITH KEY FROM THE TEST DEVELOPERS VOL  | none | Not found in production |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg` | UONIPE GLOBAL STAN EDITION DIGITAL DESIGN WITH AN INTROD | — | DIGITAL DESIGN WITH AN INTRODUCTION TO THE VERILOG HDL, VH | medium | Ambiguous — several books fit |
| `WhatsApp Image 2026-12-08 at 8.47.58 PM.jpeg` | EDITION GLOBAL EDITION PROCESSOR MANAGEMENT ERROR MEMORY | — | MODERN OPERATING SYSTEMS 5TH ED — TANENBAUM | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg` | GLOBAL ONTYINP EDITION CRYPTOGRAPHY AND NET WORKSECURITY | — | PRINCIPLES OF HORTICULTURE 8TH ED — ADAMS | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.00 PM.jpeg` | 2TH EOITION COMPILERS PRINCIPLES TECHNIQUES AND TOOL ALF | — | COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, 2ND ED — AHO | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.01 PM.jpeg` | EDITION IS PAKISTAN MAN UFACTUREDI IN GLOBAL THIS AND IN | — | ARTIFICIAL INTELLIGENCE A MODERN APPROACH 4TH ED — RUSSELL | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM (1).jpeg` | THIS TOF R APPLY INGUMLAND PATTERNS AN INTRODUCTION TO O | — | APPLYING UML AND PATTERNS AN INTRODUCTION TO OBJECT-ORIENT | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM.jpeg` | THIS ARTIFICIAL HOR INTELLIGENCE STRUCTURES AND STRATEGI | — | ARTIFICIAL INTELLIGENCE STRUCTURES AND STRATEGIES FOR COMP | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | VOLUME METRI W B MCKAY 5TH EDITION PEARSON ALWAYSLE | — | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH ED — MCKAY | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM (1).jpeg` | CHEMICAL THERMODYNAMICS CLASSICAL STATISTICAL AND IRREVE | — | CHEMICAL THERMODYNAMICS CLASSICAL, STATISTICAL AND IRREVER | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | PONSTRICUO 2 VOLUME METRIC W B MCKAY 4TH EDITION PEARSON | — | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED — MCKAY | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM (1).jpeg` | GLOBAL THIS EDITION TO CALCULUS THOMAS FIFTEENTHEDITION  | — | THOMAS' CALCULUS 15TH ED — HASS | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM.jpeg` | OFTHIS THE UNAUTHORIZED CIRCULATION EDITON CHEMICAL AND  | — | CHEMICAL AND PROCESS THERMODYNAMICS 3RD ED WITH CD — KYLE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.07 PM.jpeg` | TQM TOTA QUALIIYMANAGEMENT 5E DALE H BESTERFIELD I CAROL | — | TOTAL QUALITY MANAGEMENT 5TH ED. — BESTERFIELD | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.08 PM.jpeg` | 12TH EDITION OPERATIONS MANAGEMENT SUSTAINABILITY AND SU | — | OPERATIONS MANAGEMENT SUSTAINABILITY AND SUPPLY CHAIN MANA | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.09 PM.jpeg` | 9TH EDITION THIS PROBABILITY STATISTICS AND FOR ENGINEER | — | PROBABILITY AND STATISTICS FOR ENGINEERS AND SCIENTISTS 9T | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM (1).jpeg` | EASTERN MARKETING OF OO EDITION AGRI CLTURAL AL RODUCTS  | — | INTERNATIONAL MARKETING WITH COURSEMATE ONLINE ACCESS 10TH | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM.jpeg` | ENVIRONMENTAL POLLUTION AND AGRICULTURE PAKISTAN PERSPEC | — | ENVIRONMENTAL POLLUTION & AGRICULTURE PAKISTAN PERSPECTIVE | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMICAL ENGINEERING V | — | COULSON & RICHARDSON'S CHEMICAL ENGINEERING VOL-3 (CHEMICA | low | Needs review — low confidence |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM.jpeg` | ENTOMOLOGY FOR BEGINNERS AZHAR ABBASKHAN | — | ENTOMOLOGY FOR BEGINNERS — ABBAS | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMICAL ENGINEERING J | — | COULSON & RICHARDSON'S CHEMICAL ENGINEERING SOLUTIONS TO T | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (2).jpeg` | WILEY INDIA EOTTION TRANSPORT PHENOMENA 2TH EDITION WILE | — | TRANSPORT PHENOMENA 2ND ED — BIRD | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM.jpeg` | PRINCIPLES AND PRACTICES OF AGRICULTURAL STRUCTURES AND  | — | PRINCIPLES AND PRACTICES OF AGRICULTURAL STRUCTURES AND EN | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE ONLIN ERESOURCE | — | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIO | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCOTION AND DIS TRI | — | MICROWAVE ENGINEERING — KRISHNAMURTHI | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM.jpeg` | ELSEVIER PRINCIPLES PRACTICE CHEMICAL AND ECONOMICS ENGI | — | CHEMICAL ENGINEERING DESIGN PRINCIPLES, PRACTICE AND ECONO | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM (1).jpeg` | THEORY AND PRACTICE OF WATER AND WASTEWATER TREATMENT RO | — | THEORY AND PRACTICE OF WATER AND WASTEWATER TREATMENT — DR | high | Identified — high confidence |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCOTION AND DIS TRI | — | MICROWAVE ENGINEERING — KRISHNAMURTHI | medium | Needs review — medium confidence |
| `WhatsApp Image 2026-12-08 at 8.48.15 PM.jpeg` | FUN DAMENTALSOF DIGITAL TELEVISION TRANSMISSION GERALD W | — | FUNDAMENTALS OF DIGITAL TELEVISION TRANSMISSION — COLLINS | high | Identified — high confidence |

## Duplicates

Identical files (same SHA-256) — only one is used:

* `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg`, `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg`

Different photos of the **same book** — one is chosen per book so a book is
never written twice:

* **QUICK REVIEW SERIES FOR BDS 4TH YEAR CONSERVATIVE DENTISTRY ** — 2 images:
  * `WhatsApp Image 2026-12-08 at 8.47.15 PM (1).jpeg` (score 4.4)
  * `WhatsApp Image 2026-12-08 at 8.47.24 PM.jpeg` (score 4.345)
* **QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDICIN** — 3 images:
  * `WhatsApp Image 2026-12-08 at 8.47.17 PM (1).jpeg` (score 4.433)
  * `WhatsApp Image 2026-12-08 at 8.47.27 PM.jpeg` (score 4.433)
  * `WhatsApp Image 2026-12-08 at 8.47.29 PM (1).jpeg` (score 4.649)
* **THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USING ASSEMBLY** — 2 images:
  * `WhatsApp Image 2026-12-08 at 8.47.36 PM.jpeg` (score 4.412)
  * `WhatsApp Image 2026-12-08 at 8.47.46 PM.jpeg` (score 4.412)

## Ambiguous matches (manual review required)

| Image | Detected title | Candidates that fit |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg` | O 3TH EDITION DISCRETE TIME SIGNAL PROCESSING  | DISCRETE-TIME SIGNAL PROCESSING 3RD ED — OPPENHEIM; DISCRETE-TIME SIGNAL PROCESSING 2RD ED |
| `WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg` | EDITION GLOBAL EDITION MAN MALAY ELECTRONICS F | ELECTRONICS FUNDAMENTALS: CIRCUITS, DEVICES &  — FLOYD; ELECTRONICS FUNDAMENTALS CIRCUITS, DEVICES & A |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg` | CONCRETE STRUCTURES PART I 4TH EDITION ZAHID A | CONCRETE STRUCTURES PART-I 4TH ED — SIDDIQI; CONCRETE STRUCTURES PART-II 4TH ED |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg` | CONCRETE STRUCTURES PART II 4TH EDITION ZAHID  | CONCRETE STRUCTURES PART-II 4TH ED — SIDDIQI; CONCRETE STRUCTURES PART-I 4TH ED |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg` | UONIPE GLOBAL STAN EDITION DIGITAL DESIGN WITH | DIGITAL DESIGN WITH AN INTRODUCTION TO THE VER — MANO; DIGITAL DESIGN WITH AN INTRODUCTION TO THE VER |

## Needs review

| Image | Detected title | Best candidate | Why it is not applied |
|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUITS KATSON BOOKS | ELECTRONIC DEVICES AND CIRCUITS | only a partial title match and no author confirmation |
| `WhatsApp Image 2026-12-08 at 8.47.08 PM.jpeg` | TEXT BOOKOF ORTHODONTICS SANDEEP GOYAL CBS C | TEXTBOOK OF ORTHODONTICS | short title matches and the author agrees, but the title alone is weak |
| `WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg` | ELSEVIER S FOR QUICK REVIEW SERIES BDS 4THYE | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODO | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM.jpeg` | ELSEVIER MOSBY S REVIEW FOR THE NBDE SE PART | MOSBY'S REVIEW FOR THE NBDE PART ONE 2ND ED | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg` | COMPLIMENTARY EBOOK WITH DIGITAL RESOURCES A | PATHOLOGY ILLUSTRATED WITH ONLINE ACCESS 8TH | only a partial title match and no author confirmation |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM.jpeg` | LIM EHTARY E BOOK WITH DIGITAL RES OUREES 3R | HUMAN ANATOMY & PHYSIOLOGY 3RD ED | only a partial title match and no author confirmation |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg` | COM PLIMENTARYE BOOK WITH DIGITAL RESOURCES  | TEXTBOOK OF ENDODONTICS WITH CD | only a partial title match and no author confirmation |
| `WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg` | CDNPLIMENTARY EBOOK WITH DIGITAL RESOURCES A | ENDODONTICS PRINCIPLES AND PRACTICE (COMPLIM | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM (1).jpeg` | ECT ELSEVIER ELIMI PERIODONTOLOGY EXAM PRE P | CONSERVATIVE DENTISTRY EXAM PREPARATORY MANU | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM (1).jpeg` | BHUTAN INDIA MALDIVES NEPAL PAKISTAN AND SBI | TEN CATE'S ORAL HISTOLOGY DEVELOPMENT, STRUC | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg` | COMPLIMENTARY E BOOK WITH DIGITAL RESOURCES  | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg` | COMPLIMENTARY E BOOKITH DIGITAL RESOURCES AT | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.47.33 PM.jpeg` | TH DATA AND COMPUTER COMMUNICATIONS 10TH EDI | DATA AND COMPUTER COMMUNICATIONS 10TH ED. | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.47.35 PM.jpeg` | NEONLY SOFTWARE ENGINEERING 10E 010 0100 010 | SOFTWARE ENGINEERING 10TH ED. | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | EONSTRUCION 3 METRIC W B MCKAY 5TH EDITION P | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH  | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM.jpeg` | POWER THISE MANU TOR ELECTRONICS 4TH EDITION | POWER ELECTRONICS: DEVICES, CIRCUITS AND APP | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM.jpeg` | CENGAGE 2TH EDITION SOH RH8C2 MECHATRONICS S | MECHATRONICS SYSTEM DESIGN 2ND ED | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (2).jpeg` | TAMB SHAH BILERAL EVOLUTION OFTOWN PLANNING  | EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH  | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM (1).jpeg` | LBOD DRAINAGE OF IRRIGATED LANDS PROF DR LQB | DRAINAGE OF IRRIGATED LANDS (LBOD) | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM.jpeg` | 5TH EDITION 2015 IRRIGATION AND HYDRAULIC ST | IRRIGATION & HYDRAULIC STRUCTURES THEORY, DE | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.47.50 PM.jpeg` | N TO 2TH EDITION SYSTEMS SIGNALS AND ALANV O | SIGNALS AND SYSTEMS 2ND ED | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM.jpeg` | WILEY INDIAEDITION FLUID MECHANICS ROBERT W  | FLUID MECHANICS 9TH ED | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg` | GLOBAL ONTYINP EDITION CRYPTOGRAPHY AND NET  | PRINCIPLES OF HORTICULTURE 8TH ED | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.48.00 PM.jpeg` | 2TH EOITION COMPILERS PRINCIPLES TECHNIQUES  | COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM (1).jpeg` | THIS TOF R APPLY INGUMLAND PATTERNS AN INTRO | APPLYING UML AND PATTERNS AN INTRODUCTION TO | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | VOLUME METRI W B MCKAY 5TH EDITION PEARSON A | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | PONSTRICUO 2 VOLUME METRIC W B MCKAY 4TH EDI | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH  | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM (1).jpeg` | GLOBAL THIS EDITION TO CALCULUS THOMAS FIFTE | THOMAS' CALCULUS 15TH ED | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.48.07 PM.jpeg` | TQM TOTA QUALIIYMANAGEMENT 5E DALE H BESTERF | TOTAL QUALITY MANAGEMENT 5TH ED. | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM (1).jpeg` | EASTERN MARKETING OF OO EDITION AGRI CLTURAL | INTERNATIONAL MARKETING WITH COURSEMATE ONLI | only a partial title match and no author confirmation |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMICAL E | COULSON & RICHARDSON'S CHEMICAL ENGINEERING  | title partially matches but the cover disagrees with this record: unex |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM.jpeg` | ENTOMOLOGY FOR BEGINNERS AZHAR ABBASKHAN | ENTOMOLOGY FOR BEGINNERS | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMICAL E | COULSON & RICHARDSON'S CHEMICAL ENGINEERING  | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (2).jpeg` | WILEY INDIA EOTTION TRANSPORT PHENOMENA 2TH  | TRANSPORT PHENOMENA 2ND ED | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE ONL | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND | most title words and the author agree, but the title is not fully prin |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCOTION | MICROWAVE ENGINEERING | title matches, but the cover does not print this record's author |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCOTION | MICROWAVE ENGINEERING | title matches, but the cover does not print this record's author |

## Not found in production

| Image | Detected title | Closest catalogue row |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` | ACCORDING TO THE NEW SYLLABUS QUANTITY SURVEYING CIVIL 232 | SURVEYING (VOLUME-1) 4TH ED |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE ONLIN ERESOURCES  | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED IN |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg` | FUN DAMENTALSOF 7TH EDITION DATA BASESYSTEMS RAMEZELMASRI  | PRACTICE TESTS PLUS WITH KEY FROM THE TEST DEVELOP |

