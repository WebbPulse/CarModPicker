# Static UI assets

Reserved for manufacturer logos and part category icons. Both directories are empty, and nothing in the backend reads them: there is no startup sync to the storage bucket, so adding a file here has no effect today.

## Layout

- **manufacturers/** is for one file per make, named `<slug>.<ext>`, such as `aston-martin.png`.
- **categories/** is for one file per part category, named `<name>.<ext>`, such as `exhaust.svg`.
