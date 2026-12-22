# nyms.labelled

Names nobody knows, read from their place: after a label only a person follows
(“Navn: Zerlinda Markovitz”, a “Deltagere:” list), after the close of a letter (“Med venlig
hilsen”, then the name on the next line), nyms#106 and nyms#123, or above the street of the
person the letter greets (nyms#149).

The words of such a name are in no list, so the place is all there is to go by, and a form may
hold something else there (“Navn: Ikke oplyst”, “Attendees: Sales Director”). So a name here is
one line or part of one, two to four words, none of them an everyday word, a job or a heading.
It is also only ever added: where another detector already reads a name, that reading stands
(`nyms.detect.detect_raw()`).

```pycon
>>> [s.text for s in LabelledNames()("Navn: Zerlinda Markovitz\nTlf. 12 34 56 78")]
['Zerlinda Markovitz']
>>> [s.text for s in LabelledNames()("Med venlig hilsen\n\nZerlinda Markovitz\nAdvokat")]
['Zerlinda Markovitz']
>>> LabelledNames()("Name: Not Applicable")
[]
>>> [s.text for s in LabelledNames()("Zorbeth Quorndal\nVestergade 12\n\nKære Zorbeth,")]
['Zorbeth Quorndal']
```

### Module Attributes

| [`MAX_LISTED`](#nyms.labelled.MAX_LISTED)   | how many lines under a label are read as its list   |
|---------------------------------------------------------------|-----------------------------------------------------|
| [`MAX_LINE`](#nyms.labelled.MAX_LINE)     | how long a label, or a line that is a name, may be  |

### Classes

| [`LabelledNames`](#nyms.labelled.LabelledNames)([name, entity_type, score])   | The detector: `LabelledNames()(text)` gives the names read from their place.   |
|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### *class* nyms.labelled.LabelledNames(name='labelled_name', entity_type='PERSON', score=0.6)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The detector: `LabelledNames()(text)` gives the names read from their place.

#### score *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.6*

strong enough to win over a guess that runs on to the next line, and weaker than any
name read by a word of its own

### nyms.labelled.MAX_LINE *= 160*

how long a label, or a line that is a name, may be

### nyms.labelled.MAX_LISTED *= 200*

how many lines under a label are read as its list
