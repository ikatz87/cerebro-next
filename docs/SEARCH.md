# Human-text search

Existing text searches compare Unicode canonical forms and ignore case.
A second comparison accepts Serbian Latin `č/ć → c`, `š → s`, `ž → z`
and `đ → dj` in either the query or the stored text. Results return the
original stored text. A record matching several fields still appears once.
Percent signs and underscores are literal characters.

| Module | Fields in existing text search |
| --- | --- |
| Assets | Name. A full serial number can also match literally. |
| Bills | Bill name. |
| Calendar | Title, description, location. |
| Contacts | Full name, nickname, tags and existing related-contact names in broad search. Combined filters keep their previous scope. |
| Forge | Tool name and description. |
| Learning | Concept name and description. |
| Links | Link title and, in the local observations search, observation content. |
| Notes | Title, content, category and tags in the text query. |
| Organizations | Organization name. |
| Places | Name, address and city. |
| Projects | Project name, and record title and content. Record source keeps its existing literal substring comparison. |
| Shopping | Item name, brand and note. List name is searchable globally. |
| Tasks | Title and description. |
| Timeline | Timeline, branch and event titles and descriptions. |
| Workflows | Workflow and trigger names. |

An exact canonical, case-insensitive match ranks above a transliterated
match within the same module and entity provider where relevance ordering
applies. Existing tie-breakers and global interleaving of entity providers
still apply. Existing date, status, workspace, scope, and Trash filters
continue to constrain results before pagination.

Identifiers, serial numbers, URLs, source references, email addresses and
codes keep their existing comparisons. Dedicated metadata and lifecycle
filters keep their existing validation and comparisons except for the human
text fields listed above. Forge and Workflows search only existing definition
metadata. Scripts, execution inputs and outputs, credentials and secret values
are outside those searches. Local-only searches still use their existing
commands.
