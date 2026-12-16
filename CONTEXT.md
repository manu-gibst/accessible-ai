# Accessible AI

Turns a photo of a question into an answer, grounded in each person's own uploaded course and reference material.

## Language

### People and spaces

**Workspace**:
One person's private photos, chats and Knowledge Base on the hosted server.
_Avoid_: account, user folder

**Invitee**:
A person the owner has invited, who has their own Workspace.
_Avoid_: user, member, friend

### Knowledge

**Knowledge Base**:
The material in one Workspace that answers draw on: text documents and Slide Decks.
_Avoid_: library, documents, KB

**Slide Deck**:
A lecture's slides as one PDF, one slide per page. Inside a Knowledge Pack the builder decides what is a Slide Deck; outside one, a mostly-landscape PDF is taken to be one.
_Avoid_: presentation, lecture file

**Slide Record**:
The written description of one slide (title, text, equations, visual, concepts, synonyms, questions) that answers use to find and cite it.
_Avoid_: slide summary, slide metadata

**Reference Document**:
A text-led document such as a policy, manual or set of notes, organised in sections rather than slides.
_Avoid_: text document, doc

**Section Record**:
The written description of one section of a Reference Document (title, page range, summary, keywords, synonyms) that answers use to find and cite it.
_Avoid_: chunk, excerpt (an excerpt is a fixed-size cut of raw text, not a section)

**Knowledge Pack**:
One folder of Slide Decks and Reference Documents (subfolders included) with a single set of Slide Records and Section Records for all of them, written by a person's own Claude on their own computer. There is one Knowledge Base per Workspace: uploading a Knowledge Pack deletes the old Knowledge Base and puts the new one in its place.
_Avoid_: export, bundle, prebuilt index, course pack
