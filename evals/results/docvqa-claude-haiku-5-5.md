# docproof on real documents: DocVQA (claude-haiku-5-5)

50 questions sampled at random (seed 2026) from the 5,349 DocVQA validation questions: real scanned pages (letters, forms, tables, reports) from the UCSF Industry Documents Library, with answers written by people. Each page was uploaded to docproof with no type given, and the question asked about that page. The same model got the same page and question the chat way.

A right answer contains one of the people's answers (case and punctuation ignored, numbers as numbers). That's looser than DocVQA's own ANLS metric, so these numbers can't be compared with published results.

## Answers

| | docproof | Chat way |
|---|---|---|
| Right answer | 42/50 (84%) | 49/50 (98%) |
| ...as the short first line (chat) | | 46/50 (92%) |
| Right, and every claim proven on the page | 32/50 (64%) | (nothing is checked) |
| Quotes not on the page | 8 of 59 | 14 of 65 |
| Quotes only roughly on the page | 4 of 59 | 8 of 65 |
| Cost | $0.122 (reading $0.075) | $0.022 |

## What docproof told the reader

| Outcome | Questions |
|---|---|
| proven, right | 32 |
| right, not proven | 10 |
| wrong or not found, flagged | 7 |
| proven, but not the answer | 1 |

"Proven, but not the answer" is the case that matters most: a claim marked proven that doesn't contain the people's answer. Each one is listed below to check by hand: it may be a wrong answer whose quote is really on the page, or a right one worded differently from the label.

## Reading the pages

- Types detected: {'other': 48, 'invoice': 2}
- Sent to review: 25 of 50 pages
- Words found on a page (OCR or text layer): median 118, fewest 1
- Key facts proven on the page: 222 of 445

## To check by hand

- **right, not proven** · What are the cash and cash equivalents (Notes 1 and 14) for 2008? → people: $10,768 · docproof: [weak] Cash and cash equivalents (Notes 1 and 14) for 2008 were $10,768 million.; [note] The figure was read from a scanned page, and the document is marked as needing review, so it should be checked against the original.
- **right, not proven** · Which is the project with the highest(highest value) priority? → people: 55. sand/inorganics in tobacco / sand/inorganics in tobacco · docproof: [unverified] The project with the highest priority value is 55. Sand/Inorganics in Tobacco.; [verified] Its priority value is 17.0.; [note] This reads the highest priority as the highest number in the Priority column; if a lower number means higher priority, the answer would differ.
- **wrong or not found, flagged** · Who is the Executive Director ? → people: William J. Pascrell, III · docproof: [weak] William J. Paserell, III is the Executive Director.; [note] This answer comes from a document marked as needing review, so the name and title should be checked against the original.
- **right, not proven** · What is the next step after "Initiate Priority Designation"? → people: PROPOSE PRIORITY DESIGNATION / Propose Priority Designation · docproof: [weak] The step that follows Initiate Priority Designation is Propose Priority Designation.; [note] This flowchart page is marked NEEDS REVIEW, so the step order should be checked against the original document.
- **wrong or not found, flagged** · What is the phone number written in the ‘slip’? → people: 312 - 431 - 3680 / 312-431-3680 · docproof: [note] The phone number in the Phone field is hard to read reliably from the text, the area code is unclear, and the slip needs review by a person to confirm it.
- **wrong or not found, flagged** · What is the date of the message? → people: 2/25/80 · docproof: [note] The message slip has a handwritten date in the Date field, but the OCR text does not give a readable date, so the date could not be confirmed from the sources.; [note] The document is marked NEEDS REVIEW, so the handwritten date should be checked against the original slip before it is relied 
- **right, not proven** · How many animals receive 0.30% of Lysine and 0.15% Threonine? → people: 9 / 9 animals · docproof: [unverified] The table lists 9 animals at 0.30% lysine and 0.15% threonine.; [note] The source is marked NEEDS REVIEW, so this figure should be checked against the original document.
- **right, not proven** · What is the date mentioned at the bottom of the page? → people: January 18th, 1944 · docproof: [weak] The date at the bottom of the page is January 18th, 1944.
- **right, not proven** · How many competetive smokers are taking part in the B1G4F multibrand intercept program? → people: 500 · docproof: [unverified] The test objective covers 500 competitive smokers taking part in the B1G4F multibrand intercept program.
- **wrong or not found, flagged** · what is the total number of items? → people: 1 · docproof: [unverified] The total number of items is one.; [note] This document is marked as needing review, so the count should be checked against the original.
- **proven, but not the answer** · What is the smooth move when the beach party begins? → people: always have plenty of camels ready when the beach party begins. / Always have plenty of Camels ready when the beach party begins. · docproof: [verified] The smooth move when the beach party begins is to always have plenty of Camels ready.; [note] This advice comes from an advertisement that is marked as needing review.
- **right, not proven** · What is the first line of text printed on the top of the page? → people: Visiting · docproof: [unverified] The first line of text printed at the top of the page is "VISITING COMMITTEES".; [note] This document is marked NEEDS REVIEW, and the heading was read from the page image because the OCR text did not capture it.
- **wrong or not found, flagged** · What does the image of the gun represent? → people: criminals / Criminals · docproof: [note] The sources do not say what the gun image represents; they describe the flyer's cartoon images but do not link the gun to any item.
- **right, not proven** · What is the tagline of ESSENZA DI WILLLS? → people: YOUR ESSENCE. YOUR SOUL. / YOUR ESSENCE YOUR SOUL · docproof: [unverified] The tagline of Essenza di Wills is "Your Essence. Your Soul."; [note] The tagline was read from the page image because the OCR text of this page does not include it, and the document needs review.
- **right, not proven** · Which option is marked, "CA" or "CN"? → people: CN · docproof: [unverified] The option marked is CN.; [unverified] The CA box is empty and not marked.; [note] This answer is read from the scanned page image, not the OCR text, and the document is marked as needing review, so a person should confirm the checkbox.
- **right, not proven** · What is the 'conformance to specifications' for G-7-1? → people: 99.00% · docproof: [unverified] The conformance to specifications for G-7-1 is 99.00%.; [unverified] The G-7-1 figure was read from the scanned page image, and its row is not in the OCR text, so it should be checked by a person.
- **wrong or not found, flagged** · What is the code for Unacceptable? → people: 1 · docproof: [unverified] The rating scale runs from Unacceptable to Comprehensive.; [note] The code number for Unacceptable is printed beneath that word on the page image, but the OCR text does not include that number, so a person should confirm it against the original page.
- **wrong or not found, flagged** · What is the reason for fewer teenagers? → people: birth dearth of the '80's / Birth dearth of the '80's · docproof: [unverified] The slide gives a birth dearth in the 1980s as the reason for fewer teenagers.

Chat way, not right:

- What is the date of the message? → **2/25/82** (as best I can read the handwriting)
