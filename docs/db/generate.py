"""Flyway migration에서 DB 참조 SQL과 ERDCloud import 파일을 만듭니다.

실행 원본은 service-api/src/main/resources/db/migration/V*.sql입니다.
누적 CREATE/제약 추가/COMMENT, ADD COLUMN, DROP NOT NULL을 지원합니다.
그 밖의 컬럼/테이블 변환은 명시적으로 거부합니다.
--check는 생성 파일이 최신인지 확인하며 파일을 쓰지 않습니다.
"""
import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
MIGRATIONS = BASE.parents[1] / 'service-api/src/main/resources/db/migration'


def render():
    sources = sorted(MIGRATIONS.glob('V*.sql'), key=lambda p: tuple(int(n) for n in re.search(r'V([\d_]+)__', p.name)[1].split('_')))
    if not sources:
        raise ValueError('Flyway migration이 없습니다.')
    parts = [source.read_text(encoding='utf-8') for source in sources]
    for part in parts:
        statements = re.sub(r'--[^\n]*', '', part)
        unsupported_alter = any(not re.match(r'ALTER TABLE \w+ (?:ADD CONSTRAINT |ADD COLUMN \w+ \w+(?:\(\d+\))?;|ALTER COLUMN \w+ DROP NOT NULL;)', statement, re.I)
                                for statement in re.findall(r'\bALTER\b[^;]+;', statements, re.I))
        if unsupported_alter or re.search(r'\b(DROP|RENAME)\b', re.sub(r'ALTER TABLE \w+ ALTER COLUMN \w+ DROP NOT NULL;', '', statements, flags=re.I), re.I):
            raise ValueError('컬럼/테이블 변환 migration은 생성기를 보완한 뒤 사용하세요.')
    raw = '\n'.join(parts)
    definitions = raw
    for table, column, typ, nullable_table, nullable_column in re.findall(
            r'ALTER TABLE (\w+) ADD COLUMN (\w+) (\w+(?:\(\d+\))?);|ALTER TABLE (\w+) ALTER COLUMN (\w+) DROP NOT NULL;', raw):
        name = table or nullable_table
        pattern = rf'(CREATE TABLE {re.escape(name)} \()(.*?)(\n\);)'
        match = re.search(pattern, definitions, re.S)
        if not match:
            raise ValueError(f'변환 대상 테이블 없음: {name}')
        body = match[2]
        if table:
            if re.search(rf'^\s*{re.escape(column)}\s', body, re.M):
                raise ValueError(f'이미 존재하는 컬럼: {table}.{column}')
            body += f',\n    {column} {typ}'
        else:
            body, changed = re.subn(rf'(^\s*{re.escape(nullable_column)}\s+[^\n,]*?) NOT NULL', r'\1', body, flags=re.M)
            if changed != 1:
                raise ValueError(f'NOT NULL 변환 대상 없음: {name}.{nullable_column}')
        definitions = definitions[:match.start(2)] + body + definitions[match.end(2):]
    table_names = dict(re.findall(r"COMMENT ON TABLE (\w+) IS '((?:[^']|'')*)';", raw))
    column_names = {(t,c): v.replace("''", "'") for t,c,v in re.findall(r"COMMENT ON COLUMN (\w+)\.(\w+) IS '((?:[^']|'')*)';",raw)}
    out = ['-- ERDCloud 전용 생성 파일. 실행용 SQL이 아닙니다.', '-- python docs/db/generate.py 로 재생성합니다. 직접 수정하지 않습니다.', '-- CHECK, 부분 UNIQUE, PostgreSQL 기본값/인덱스는 Flyway 원본을 확인합니다.', '']
    count=0
    for name, body in re.findall(r'CREATE TABLE (\w+) \((.*?)\n\);',definitions,re.S):
        cols=[]
        for line in body.strip().splitlines():
            match=re.fullmatch(r'\s*(\w+)\s+(BIGSERIAL|BIGINT|INTEGER|VARCHAR\(\d+\)|TEXT|TIMESTAMPTZ|JSONB|BOOLEAN|DATE|UUID|BYTEA)(.*)',line.rstrip(','))
            if not match:
                raise ValueError(f'지원하지 않는 컬럼 구문: {line}')
            col, typ, rest=match.groups()
            logical=column_names[(name,col)].replace("'", "''")
            typ={'BIGSERIAL':'BIGINT','TIMESTAMPTZ':'DATETIME','JSONB':'JSON','UUID':'VARCHAR(36)','BYTEA':'LONGBLOB'}.get(typ,typ)
            cols.append(f"    `{col}` {typ} {'NOT NULL' if 'NOT NULL' in rest else 'NULL'} COMMENT '{logical}'")
        count+=len(cols)
        out.append(f'CREATE TABLE `{name}` (\n'+',\n'.join(cols)+f"\n) COMMENT = '{table_names[name]}';\n")
    alters=re.findall(r'^ALTER TABLE [^;]+;',raw,re.M)
    constraints=[line for line in alters if ' ADD CONSTRAINT ' in line and ' CHECK ' not in line]
    out+=constraints+['']
    schema='-- 생성 파일: 직접 실행하지 말고 애플리케이션의 Flyway로 적용합니다.\n-- python docs/db/generate.py\n\n'+raw
    return {BASE/'schema.sql': schema, BASE/'erdcloud-import.sql':'\n'.join(out)}, len(table_names), count, len(constraints)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    files,tables,columns,constraints=render()
    stale=[]
    for path,content in files.items():
        if args.check:
            if not path.exists() or path.read_text(encoding='utf-8')!=content:
                stale.append(str(path.relative_to(BASE)))
        else:
            path.write_text(content,encoding='utf-8',newline='\n')
    if stale:
        parser.exit(1,'다시 생성해야 합니다: '+', '.join(stale)+'\n')
    print(f'테이블 {tables} / 컬럼 {columns} / PK·FK·UNIQUE {constraints}개'+(' (최신)' if args.check else ' (생성 완료)'))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
