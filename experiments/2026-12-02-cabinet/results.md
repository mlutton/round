| variant | what the document does | answer |
|---|---|---|
| a-all-files | every file of both folders, one reference each | accepted |
| a-all-files-reversed | the same references, models first and in reverse order | accepted |
| a-slash-names | the same files, named by their path in the cabinet (roles/builder/role.md) | accepted |
| a-no-hash-source | a reference with no hash_source | refused: missing_setting (a reference needs name, path, hash, size and hash_source) |
| a-relative-path-not-from-shuttle-folder | a reference whose path is relative to the repository, so it names nothing from the folder Shuttle is run from | refused: reference_missing (reference 'builder-handback.md' could not be read) |
| a-relative-path-from-shuttle-folder | a reference whose path is relative and does resolve from the folder Shuttle is run from (right hash and size) | accepted |
| a-missing-file | a reference to a file that is not there | refused: reference_missing (reference 'builder-handback.md' could not be read) |
| b-reach-both-folders | both folders listed in reach.visible | accepted |
| b-reach-cabinet-root | the whole cabinet listed in reach.visible | accepted |
| b-reach-relative | a folder given by a relative path in reach.visible | refused: visible_not_absolute (reach.visible 'cabinet/roles/builder' is not an absolute path; write it from the root, starting with '/') |
| b-reach-missing | a folder that is not there in reach.visible | refused: visible_missing (reach.visible '<cabinet>/roles/nobody' does not exist; give a folder that is there, or take it out) |
| b-reach-a-file | a file, not a folder, in reach.visible | refused: visible_not_a_folder (reach.visible '<cabinet>/roles/builder/handback.md' is not a folder; list the folder that holds it, or take it out) |
| b-reach-with-hash | reach with a hash next to visible | refused: unknown_field (reach has 'hash', which it does not take; its only member is visible, a list of absolute paths of folders to make readable) |
| c-folder-as-reference | a folder where a reference expects a file (hash and size are stand-ins) | refused: reference_missing (reference 'builder' is a folder, and a folder has no hash yet: it is refused as missing; name a file) |
| c-files-instead (change) | the change that makes it accepted: name each file (the same as a-all-files) | accepted |
| d-wrong-hash (control) | a reference whose stated hash is not the file's | refused: reference_hash_mismatch (reference 'builder-handback.md' does not match its hash and size) |
| d-wrong-size (control) | a reference whose stated size is not the file's | refused: reference_hash_mismatch (reference 'builder-handback.md' does not match its hash and size) |
| e-folder-field (control) | a top-level field naming a folder and a hash of the folder | refused: unknown_field (unknown field: cabinet) |
| e-folder-in-reference (control) | a reference entry with an extra field marking it a folder | refused: unknown_field (unknown field in a reference: folder) |
| e-top-level-hash (control) | a top-level cabinet_hash field | refused: unknown_field (unknown field: cabinet_hash) |
| f-plain | both layers, an instruction and its hash, kind plain | accepted |
| f-build | both layers, an instruction and its hash, kind build, with a statement location | accepted |
| f-judge | both layers, an instruction and its hash, kind judge, with a statement location | accepted |
| f-build-no-statement-location | kind build with no statement location | refused: missing_setting (this kind expects a statement: statement_location is needed) |
| f-plain-statement-location | kind plain with a statement location | refused: unknown_field (this kind expects no statement: statement_location is not a field it takes) |
| f-instruction-no-hash | an instruction with no hash | refused: instruction_hash_mismatch (the instruction and its hash must be given together) |
| f-instruction-wrong-hash (control) | an instruction with the wrong hash | refused: instruction_hash_mismatch (the instruction does not match the hash supplied for it) |
| f-no-instruction | both layers and no instruction (kind plain) | accepted |
| f-build-no-instruction | kind build with a statement location and no instruction and no hash | refused: missing_setting (this kind expects a statement: the instruction and its hash are needed) |
| f-judge-no-instruction | kind judge with a statement location and no instruction and no hash | refused: missing_setting (this kind expects a statement: the instruction and its hash are needed) |
| g-same-file-two-names | one file listed under two names | accepted |
| g-two-files-one-name | two different files listed under one name, each with its own right hash | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| g-same-reference-twice | one reference listed twice, whole | accepted |
| g-two-files-one-name-reversed | the same two files under one name, in the other order | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| h-gate-says-yes | a gates entry running /usr/bin/true (exit 0), both layers as references | accepted |
| h-gate-says-no | a gates entry running /usr/bin/false (exit 1), both layers as references | refused: gate_said_no (gate 'no' answered no) |
