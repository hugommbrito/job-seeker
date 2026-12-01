# Demo persona

What the public guest account sees: a synthetic job search, rebuilt by `manage.py seed_demo`.

Every company is a well-known fictional name and every person is invented; the home location is
a public landmark. Nothing here may come from a real search (project rule 1). Dates are written
relative to the day of seeding (`-12d`, `+3d`), so the demo never goes stale.

The file is loaded through the same validation and importer as a user's own data, so a mistake
here fails `seed_demo` instead of producing a broken demo.

`mail` is a made-up inbox: three emails already read, each with its proposal waiting (an
invitation and a rejection about cards on the board, and a confirmation for an application made
elsewhere). The guest has no mailbox; nothing reaches a mail server or a model.
