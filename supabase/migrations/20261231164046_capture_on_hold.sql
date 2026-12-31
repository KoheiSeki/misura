alter table app.captures
    drop constraint ck_captures__status;

alter table app.captures
    add constraint ck_captures__status
    check (status in ('pending', 'processing', 'on_hold', 'completed', 'failed'));