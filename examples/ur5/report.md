# LeRobot video mapping comparison

**No structural regressions detected**

- Before `lerobot/berkeley_autolab_ur5@c4e26a697fc4c04776b0558f83e563d14be0109f`
- After `lerobot/berkeley_autolab_ur5@4d00d96130dbf01663629b4c3ca61d9feb97612c`
- 1,000 episodes × 3 cameras at 5 fps
- 31 identical MP4 objects, 15,484,984,177 bytes in total
- 1,943,993 video bytes inspected for sample tables, excluding identity checks

| Camera | Files | Video frames | Invalid before | Invalid after | Resolved | Frames in resolved pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| observation.images.hand_image | 1 | 97,939 | 0 | 0 | 0 | 0 |
| observation.images.image | 4 | 97,939 | 3 | 0 | 3 | 270 |
| observation.images.image_with_depth | 26 | 97,939 | 25 | 0 | 25 | 2,451 |

Of 3,000 episode-camera pairs, 28 changed. 0 became invalid. 0 changed while valid in both revisions.

| Frame coverage across all cameras | Before | After |
| --- | ---: | ---: |
| Unassigned | 2,721 | 0 |
| Assigned more than once (extra assignments) | 0 | 0 |

See [changes.csv](changes.csv) for changed or invalid pairs and [files.csv](files.csv) for coverage. Frame offsets are zero-based with the stop excluded. Counts sum camera frames separately.

Scope is limited to structural checks on episode metadata and MP4 sample tables. Passing does not establish pixel identity, sensor synchronization or correct actions.
