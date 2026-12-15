# Local protocol checks

Each runtime has a TAP test log and the actual JSON walkthrough output. All 17 tests passed on each recorded runtime. The same eleven HTTP decisions were observed. Random keys, ports and timing are not expected to repeat.

The source folder contains the exact top-level experiment files used by these checks; source-sha256.json records their hashes. Run node verify.mjs inside a copy of source/ to check it again. Earlier recording folders remain unchanged. These checks do not establish production security or vendor interoperability.
