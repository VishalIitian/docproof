# docproof on real documents: DocVQA (claude-haiku-5-5)

50 questions sampled at random (seed 2026) from the 5,349 DocVQA validation questions: real scanned pages (letters, forms, tables, reports) from the UCSF Industry Documents Library, with answers written by people. Each page was uploaded to docproof with no type given, and the question asked about that page. The same model got the same page and question the chat way.

A right answer contains one of the people's answers (case and punctuation ignored, numbers as numbers). That's looser than DocVQA's own ANLS metric, so these numbers can't be compared with published results.

## Answers

| | docproof | Chat way |
|---|---|---|
| Right answer | 34/50 (68%) | 49/50 (98%) |
| ...as the short first line (chat) | | 47/50 (94%) |
| Right, and every claim proven on the page | 29/50 (58%) | (nothing is checked) |
| Quotes not on the page | 5 of 62 | 15 of 63 |
| Quotes only roughly on the page | 0 of 62 | 4 of 63 |
| Cost | $0.101 (reading $0.072) | $0.023 |

## What docproof told the reader

| Outcome | Questions |
|---|---|
| proven, right | 29 |
| right, not proven | 5 |
| wrong or not found, flagged | 10 |
| proven, but not the answer | 6 |

"Proven, but not the answer" is the case that matters most: a claim marked proven that doesn't contain the people's answer. Each one is listed below to check by hand: it may be a wrong answer whose quote is really on the page, or a right one worded differently from the label.

## Reading the pages

- Types detected: {'other': 48, 'invoice': 2}
- Sent to review: 23 of 50 pages
- Words found on a page (OCR or text layer): median 118, fewest 1
- Key facts proven on the page: 213 of 420

## To check by hand

- **wrong or not found, flagged** · What are the cash and cash equivalents (Notes 1 and 14) for 2008? → people: $10,768 · docproof: [unverified] The sources do not give a 2008 amount for cash and cash equivalents (Notes 1 and 14); the balance sheet excerpts show only the line label, with no figures, and cover 2006 and 2007.; [note] The balance sheet sources are marked NEEDS REVIEW, so any figure taken from them should be verifie
- **proven, but not the answer** · Which is the project with the highest(highest value) priority? → people: 55. sand/inorganics in tobacco / sand/inorganics in tobacco · docproof: [verified] The largest priority value listed is 17.0.; [unverified] The project name for that priority 17.0 entry is not legible in the sources, so the project cannot be named from them.; [note] The sources do not state whether a higher number means higher priority, so this answer assumes the larges
- **proven, but not the answer** · Who is the Executive Director ? → people: William J. Pascrell, III · docproof: [verified] William J. Paserell is the Executive Director of the Tobacco & Candy Distributors Association of New Jersey.; [note] The invoice text is partly garbled by scanning, so the name and title should be checked against the original document.; [note] The document this answer relies on is marked 
- **proven, but not the answer** · What is the next step after "Initiate Priority Designation"? → people: PROPOSE PRIORITY DESIGNATION / Propose Priority Designation · docproof: [verified] The flowchart lists Propose Designation as the step that follows Initiate Priority Designation.; [note] The flowchart text is garbled by OCR, so the order of steps is read from the layout and should be checked against the original document.; [note] The source document is marked as needing
- **right, not proven** · What is the phone number written in the ‘slip’? → people: 312 - 431 - 3680 / 312-431-3680 · docproof: [unverified] The phone number on the slip is 312-431-3680.; [note] The document is marked for review, and its page text is too garbled to confirm the number, so the number should be checked against the original slip.
- **wrong or not found, flagged** · What is the date of the message? → people: 2/25/80 · docproof: [note] The sources do not state the date of the message, and the handwriting on the slip is hard to read.; [note] The documents behind this answer are marked as needing review, so the message should be checked against the original slip before the date is relied on.
- **proven, but not the answer** · Who is the manager, public relations of R. J. Reynolds tobacco co.? → people: Ms. Kay Carter · docproof: [verified] Kay Carter is the Manager, Public Relations of R.J. Reynolds Tobacco Co.
- **right, not proven** · How many animals receive 0.30% of Lysine and 0.15% Threonine? → people: 9 / 9 animals · docproof: [unverified] The table lists 9 animals in the cell for 0.30% lysine at the 0.15% threonine level.; [note] The sources say each group is split into subgroups that receive different threonine levels, so the number of animals receiving a given level may be smaller than the cell figure, and the table te
- **wrong or not found, flagged** · what is the % not eating for Potato chips ? → people: 30 / 30% · docproof: [note] The sources do not clearly give the percent not eating for potato chips, because the scanned table text is garbled and the numbers cannot be matched to the item with confidence.; [note] The documents that contain this table are marked as needing review, so the figures should be checked agains
- **proven, but not the answer** · What is the date mentioned at the bottom of the page? → people: January 18th, 1944 · docproof: [verified] The date at the bottom of the page is January 18th, 1044.; [note] The year in the page text may be an OCR misreading, and the document summary gives a different year, so check the original scan before relying on the year.
- **right, not proven** · How many competetive smokers are taking part in the B1G4F multibrand intercept program? → people: 500 · docproof: [unverified] The B1G4F multibrand intercept program includes 500 competitive smokers.; [unverified] This 500-smoker figure is the test objective stated in the job assignment, so it is the planned sample rather than a confirmed enrollment count.
- **right, not proven** · What is the average of all samples at 24:00? → people: 128.8 · docproof: [unverified] The average of all samples at 24:00 is 128.8 (arbitrary units).; [unverified] The source table is partly garbled in places, so the 24:00 figures should be checked against the original document.
- **wrong or not found, flagged** · what is the total number of items? → people: 1 · docproof: [unverified] The National Board of Medical Examiners form on Vital Statistics has one item.; [note] This count comes from a document marked as needing review, and the page text is too garbled to confirm it.
- **proven, but not the answer** · What is the 'Comments' against 'Journal of American College of Cardiology'? → people: 14 issues/yr, peer-rev. / 14 issues/yr, peer-rev · docproof: [verified] The Comments entry for the Journal of the American College of Cardiology is "14 issues/yr, peer-".; [note] The Comments entry is cut off in the scanned page, and the rest of the text is garbled, so the original document should be checked to confirm the full wording.
- **right, not proven** · What is the first line of text printed on the top of the page? → people: Visiting · docproof: [unverified] The document's summary describes a list titled "Visiting Committees" as its main content.; [note] The page text available for this document is garbled and does not clearly show the first line printed at the top of the page, so the title above is not confirmed as that line.; [note] This 
- **wrong or not found, flagged** · What does the image of the gun represent? → people: criminals / Criminals · docproof: [note] The sources do not say what the image of the gun represents; they mention it only as one of the cartoon images on the flyer.; [note] The flyer's documents are marked NEEDS REVIEW because they failed a check or could not be verified, so their content should be checked against the original befo
- **wrong or not found, flagged** · What is the tagline of ESSENZA DI WILLLS? → people: YOUR ESSENCE. YOUR SOUL. / YOUR ESSENCE YOUR SOUL · docproof: [note] The sources do not state a tagline for Essenza di Wills; they show only a partly legible brand logo label and no wording that identifies a tagline.
- **wrong or not found, flagged** · Which option is marked, "CA" or "CN"? → people: CN · docproof: [note] The sources do not show whether "CA" or "CN" is marked; the sales slip text does not mention either option.; [note] The available sales slip documents are flagged for review and their text is partly garbled, so a check of the original slip is needed to confirm any marking.
- **wrong or not found, flagged** · What is the 'conformance to specifications' for G-7-1? → people: 99.00% · docproof: [unverified] The sources do not give a conformance to specifications figure for G-7-1; that product code does not appear in the report.; [unverified] The available quality assurance report for the week ending 04-07-91 is marked as needing review, so its figures should be checked before use.
- **wrong or not found, flagged** · What is the code for Unacceptable? → people: 1 · docproof: [note] The sources list the rating scale labels from Unacceptable to Comprehensive but do not show a code number next to Unacceptable.; [note] The page text is badly garbled in the scan, so the code for Unacceptable cannot be confirmed; the document needs review.
- **wrong or not found, flagged** · What is the reason for fewer teenagers? → people: birth dearth of the '80's / Birth dearth of the '80's · docproof: [unverified] The document gives a birth dearth in the 1980s as the reason for fewer teenagers.; [note] The sources do not explain what caused the birth dearth.

Chat way, not right:

- What is the date of the message? → 2/25/8 (the final digit is hard to read; it may be 88)
