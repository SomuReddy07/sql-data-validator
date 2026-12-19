# Contributing

Thank you for taking the time to improve this project.

## Report bugs

Open an issue containing the Python and operating system versions, the command,
expected behavior, actual behavior, and a minimal synthetic CSV or SQLite
example. Remove passwords, personal data and other confidential information.

## Submit changes

1. Fork the repository and create a descriptive branch.
2. Add or update a test demonstrating the change.
3. Run `python -m unittest discover -v` from the project folder.
4. Update the README if the user-facing behavior changes.
5. Open a pull request, explaining the problem and the solution.

Prefer a small, focused change and keep the command-line tool free of mandatory
runtime dependencies. Bug fixes should retain the read-only design and avoid
including raw data in reports.

Treat fellow contributors respectfully and focus review on the code. Project
maintainers should review issues and proposed changes on their technical merits.
