import sys
import json
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import advisor_tools


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('policy_file', help='Path to course policy JSON file')
    args = parser.parse_args()

    with open(args.policy_file, encoding="utf-8") as f:
        policy = json.load(f)

    errors = advisor_tools.validate_course_policy(policy)
    if errors:
        print("REFUSED:")
        for error in errors:
            print(error)
        sys.exit(1)
    
    dest = Path(advisor_tools.COURSES) / Path(args.policy_file).name
    if Path(args.policy_file).resolve() != dest.resolve():  # already in data/courses: nothing to copy
        shutil.copy(args.policy_file, dest)
    print(f"PUBLISHED: {policy['course']} {policy['section']}")


if __name__ == '__main__':
    main()