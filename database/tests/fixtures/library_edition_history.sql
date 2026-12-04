INSERT INTO storybooks(id,source_type,created_at) VALUES(71,'LIBRARY',1);
INSERT INTO story_versions(id,storybook_id,version_no,title,topics_json,age_min,age_max,license_note,status,created_at,branching)
    VALUES(87,71,1,'旧故事','[]',3,4,'课程','DRAFT',1,0);
INSERT INTO story_pages(version_id,page_no,body_text,image_ref) VALUES(87,1,'一','none'),(87,2,'二','none');
INSERT INTO reading_sessions(id,profile_id,version_id,mode,status,end_reason,created_at,ended_at)
    VALUES(1,(SELECT min(id) FROM child_profiles),87,'PARENT_CHILD','FINISHED','USER_FINISH',1,2);
INSERT INTO reading_reports(session_id,status,summary,updated_at) VALUES(1,'READY','已读记录',2);
