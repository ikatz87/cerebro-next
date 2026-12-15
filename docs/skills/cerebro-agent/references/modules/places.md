# Places

Use `cerebro places` or the explicitly authorized Places MCP tools.
`cerebro_places_search` accepts name, address, city and a cross-field query. Follow
limit and offset through the reported total. Use `cerebro_places_get` with the
selected UUID. An address, name or coordinate match can identify several candidates.

A Place needs a name. An address and city are optional. Latitude and longitude are a
pair, including when cleared. Store user-supplied coordinates offline. Lifecycle delete
moves the Place to Trash. Restore keeps its UUID, creation time, Graph node and retained
relationships. An explicit branch uses the same Place across organizations when confirmed.

Use an existing, discovered Graph type for an explicitly requested Contact–Place
connection. Confirm its direction and both endpoints. Shared names, addresses and
Contact company text never imply a relationship. Read the organization directory
guide for branch hours, local channels and complaint selection.
