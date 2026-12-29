- XC-602: no test of this suite is red by chance from git's own tidying any more. A commit starts `git maintenance run --auto` in the background, which
  moved objects while a test cloned them. Every scratch repository of the tests is made in one place with both switches off. No check and no command changes.
